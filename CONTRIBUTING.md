# Contributing to qikly

**Users are encouraged to contribute their own tasks.** A new example task is
the contribution that helps most, especially from a domain the thirteen bundled
tasks do not cover. Today they are calculations,
clean-ups and merges on CSV files, one log summary and three vehicle sensor tasks.
A task from finance, healthcare records or logistics shows the tool working
somewhere new, which a longer list of CSV pipelines cannot.

**Sending a pull request?** Before your first one, run qikly once and post what you saw in
[Usage reports](https://github.com/gal-a/qikly/discussions/categories/usage-reports). The steps are in
[Try qikly on a library](#try-qikly-on-a-library). Typos and small docs fixes are exempt.

Found a bug, or tried it and got stuck? Use the
[install or run problem](https://github.com/gal-a/qikly/issues/new?template=install_or_run_problem.yml)
form, or tell us what happened in the
[Usage reports](https://github.com/gal-a/qikly/discussions/categories/usage-reports).

Want to work on the code itself, such as tooling, CI, typing or performance?
See [Working on the code](#working-on-the-code) at the end of this page.

## 1. Propose it first

Open a [task proposal](https://github.com/gal-a/qikly/issues/new?template=task_proposal.yml):
the domain, what the module does, one example criterion and where the data
comes from. It takes a few minutes, stops two people writing the same task,
and settles the scope before you spend time on fixtures.

## 2. What makes a good task

- **One self-contained Python module that transforms data.** It reads input
  files and writes one output: the kind of code qikly is for.
- **Requirements are the decisions, acceptance criteria are the consequences.**
  For any line, ask whether two competent developers, given only the
  requirements, could legitimately disagree about it. If they could, it is a
  decision and belongs in `requirements`, because the coding agent never sees
  `acceptance_criteria`.
- **Criteria name values, not qualities.** "An order of exactly 100.00 receives
  a discount of 10.00", not "discounts are applied correctly". A named value
  forces a test at the boundary.
- **Every criterion is reachable from the fixture rows.** A criterion no input
  row can trigger produces a test that passes whatever the code does. Eight of
  the ten bundled tasks once had one, so check each criterion against the rows.
- **Data you are free to publish.** Synthetic, or openly licensed. It ships in
  the package under Apache 2.0, so no personal or company data.

## 3. Name it

The task id names its file, its data folder and every output folder a run
writes, so it has to stay unambiguous as more tasks arrive.

- **`FAMILY_SUBJECT`, in upper case.** Words joined by single underscores, at
  least two of them, at most 32 characters: `CALC_TAX`, `ETL_NAME_SPLIT`.
- **The family says what kind of task it is.** Use an existing one when it fits:
  `CALC_` for calculations, `ETL_` for clean-ups and normalisation, `MERGE_` for
  combining sources, `AGG_` for summaries. A new domain gets a new short family,
  such as `SENSOR_` or `LEDGER_`, agreed in the proposal.
- **The subject says what it works on**, specifically enough that nobody would
  pick it for a different task: `MERGE_STOCK`, not `MERGE_DATA`.
- **No clash with an existing task, even in a different case.** `Calc_Tax` and
  `CALC_TAX` cannot both exist on Windows or macOS.
- **Never end it in `_VERIFY`.** `qikly --scaffold` adds that suffix to the tasks
  it writes.
- **Claim the id in your proposal.** That is how two contributors avoid picking
  the same one.

`tests/test_bundled_task_names.py` checks every rule above, so a clash fails the
build instead of surfacing later. One conflict it cannot see: a user's own task
with the same id replaces the bundled one in their project, without a warning. A
specific subject makes that unlikely.

## 4. The files

Everything lives under `src/qikly/inputs_public/`, named by the task id from
step 3.

| File | Contents |
|---|---|
| `config/tasks/<TASK_ID>.yaml` | The task: `task_id` matching the filename, `task_name`, `description`, `inputs`, `outputs`, `interface`, `requirements`, `acceptance_criteria`. Start from a bundled one: `qikly --explain CALC_TAX` prints it in full. |
| `data/<TASK_ID>/input_01.csv`, `input_02.csv` | The fixture rows. In the task file, write the `inputs:` paths as `inputs_private/data/<TASK_ID>/...`, like every bundled task: a run copies bundled fixtures there first. |
| `reference/<TASK_ID>/` | Optional. A hand-written implementation known to satisfy the criteria, as `MERGE_SALES` and `MERGE_STOCK` have. If you add one, add its checks to `tests/test_reference_implementations.py`. |

Two other places count the bundled tasks, so update them too:
`tests/test_demo_claims.py` asserts how many there are, and the docs say "thirteen"
in several places, including the task list in `docs/design_3_mechanism.md`.

## 5. Check it, in this order

From a clone, with `pip install -e .`:

```bash
qikly --validate --tasks <TASK_ID>         # free: structure, fixtures, placeholders, vague criteria
qikly --explain <TASK_ID>                  # free: what each agent receives
qikly --check-criteria --tasks <TASK_ID>   # one model call: criteria that contradict each other
qikly --demo --tasks <TASK_ID>             # a real run, about a cent on the default model
python -m pytest -q                        # the whole suite, offline
```

The whole suite takes 8 to 12 minutes run serially. With
`pip install pytest-xdist` it runs in parallel in a few minutes:

```bash
python -m pytest -q -n auto --dist loadgroup
```

`--dist loadgroup` matters: the tests that work in the real project folder
are marked `xdist_group("project_root")` and must run on one worker, one
after another. A new test that writes to the project folder rather than to
`tmp_path` needs the same mark.

A run that does not converge is still worth sending. Say so in the pull
request: a task that stalls tells us something too.

## 6. The pull request

Include:

- the proposal issue it closes
- the provider and model the run used, and whether it converged
- where the fixture data came from

## Adding bad-input families

`qikly --bad-inputs` edits valid inputs in small mechanical ways to see what
code still accepts. Which edits are worth trying depends on the kind of data,
and a tester's experience is what makes a family good. Families live in YAML
files in [docs/bad_input_catalogs/](docs/bad_input_catalogs/), one file per
theme; [example.yaml](docs/bad_input_catalogs/example.yaml) shows the format.

- **Scope.** A family is a character- or delimiter-level edit to a whole input:
  insert, replace, delete or duplicate something. Edits that need to know a
  field (the third CSV column, a date's month) are not supported yet.
- **Every entry has an `example`:** one seed and the result the entry must
  produce. `tests/test_bad_inputs.py` checks it.
- **Leave `expected: report_only`.** `reject` says a published rule makes the
  edited input invalid. A maintainer sets it once a reference implementation of
  that rule rejects every edited input the entry produces, and the test refuses
  it in this folder before then.
- **Quote rules, not standards you cannot.** RFC text may be quoted in a
  comment; the text of paid standards (ISO, for example) may not.
- Certify the change is yours to give (a sign-off or one line in the description) and say if an AI assistant helped, as below. One family
  or one theme per pull request is fine, and no API key is needed.

The valid inputs a run starts from live in
[docs/bad_input_seeds/](docs/bad_input_seeds/), one folder per kind of data. A
seed pack for a format you know is a good small first contribution: the
[README there](docs/bad_input_seeds/README.md) lists the rules (valid seeds, one
per file, no trailing newline).

## Try qikly on a library

Before your first pull request, please run qikly once and post what you saw. A Python project of
your own is best: you know what its code should do, so you can tell which misses matter. It is the
most useful thing a new contributor can tell us. (Typos and small docs fixes are exempt, and a
maintainer can waive it for anything else.)

**On your own project**, from its root folder, in a virtual environment:

```
pip install qikly
qikly --score your_module.py
```

It needs no API key and changes nothing of yours. `--bad-inputs` and `--scaffold` count too. Then
start a post in [Usage reports](https://github.com/gal-a/qikly/discussions/categories/usage-reports):
paste what it printed into "The result", say which command you ran, and answer "Your reading of it"
in your own words: did the list match what you would worry about, or miss something, and which
misses would you write a test for? Private code is fine: leave out or rename anything you do not
want public.

**No project handy? Use a library from a short list.** It takes about ten minutes, most of it
waiting.

1. See the list: `python tools/try_library.py --list`. Every library on it is pure Python, needs
   no network, passes its own tests, and is pinned to a commit so everyone scores the same code.
2. Run one: `python tools/try_library.py xmltodict`. Run it from a clone of this repository, with
   qikly installed (`pip install qikly`); the same qikly version is installed into the library's own
   fresh virtual environment. On Windows, add `--workdir C:/qtry/xmltodict` if a path is too long.
   **It is not a sandbox.** It runs the library's install and tests on your machine, as you. It
   passes on no API key and moves its home and temporary folders into its own folder, but a program
   that opens a file by its full path can still read it. If that matters to you (a work laptop, say),
   run it in a container, a virtual machine or a Codespace, or ask a maintainer to waive this step.
3. Paste the block it prints, which includes the source line of each fault the tests missed, into
   "The result" and answer the same question. It covers `--score` (add `--kinds` for the extra kinds
   of fault).

Two people can take the same library: a second result on the same code is worth having. Do not
open an issue or a pull request on that library from the result unless you have checked the
finding by hand.

**Add a library to the list.** Run
`python tools/try_library.py --vet https://github.com/OWNER/REPO --module PATH/TO/module.py --tests tests`.
It runs that repository's install and tests, unreviewed, so the same warning applies. It checks
that the tests pass, that qikly can plant at least 40 faults, and warns about network and process
imports in the module, then prints the entry to add to `tools/try_libraries.yaml` (add
`--extra PACKAGE` if the tests need one, such as pytest-cov). An entry takes a name, the GitHub
address, the full commit hash and plain paths and package names only: anything else is refused. Open a pull request with that entry, or propose it first with the
[library proposal form](https://github.com/gal-a/qikly/issues/new?template=library_proposal.yml).
Good candidates are small parsers, formatters and converters.

## Working on the code

The open improvement issues are listed with the
[good first issue](https://github.com/gal-a/qikly/labels/good%20first%20issue)
and [help wanted](https://github.com/gal-a/qikly/labels/help%20wanted) labels.
Comment on the one you want before you start, so two people do not pick the same
one, and ask before starting anything large. When several pull requests fix the
same issue, the one from whoever commented first is reviewed first.

### Set up

Python 3.10 or newer, and [uv](https://docs.astral.sh/uv/). From a clone:

```bash
uv sync --extra all-providers
```

`uv sync` installs the package and the `dev` group (pytest-xdist, coverage and build)
into `.venv`, from the committed `uv.lock`; CI and the release workflow
install from the same lock. Run the commands below through `uv run` (or
activate `.venv`), so the locked environment is the one that runs. `pip
install -e .` still works if you prefer it: nothing changes for anyone
installing qikly with pip.

Running the tests needs no API key and no network: the suite is offline. A key
is only needed for a real run (`qikly --demo`), see
[provider key setup](docs/PROVIDER_KEY_SETUP.md).

### Use your checkout in other projects

From the qikly checkout, run `uv tool install --editable .` once. In another
project, run `qikly --version` and check that the package path points to
your checkout's `src/qikly`. A project-local command can take precedence on
PATH. Python source edits and branch switches take effect on the next run.
If dependencies or entry points change, reinstall the tool from the checkout.

The tool has its own Python. To score tests that need another uv project's
installed dependencies, run this from that project with your checkout path:

```bash
uv run --no-sync --with-editable /path/to/qikly qikly --score pricing.py --with-tests tests
```

### Run the tests the way CI does

```bash
uv run pytest -q -n auto --dist loadgroup
```

CI runs this on Python 3.10 to 3.14, on Linux, plus Windows and macOS. Keep
`--dist loadgroup`: without it, two tests that share the project folder can race
on different workers and fail for reasons that are not bugs. Serial runs take
8 to 12 minutes.

### Lint it

```bash
uvx ruff==0.17.6 check
uvx ruff==0.17.6 format --check
```

`ruff format` (without `--check`) fixes the layout in place, at 100 characters a line.
The commit that first formatted the code is listed in `.git-blame-ignore-revs`, so
`git blame` can skip it: run `git config blame.ignoreRevsFile .git-blame-ignore-revs`
once in your clone (GitHub's blame view already does).

CI runs the same command in a `lint` job and fails on new errors. The rules are the
ones in `pyproject.toml`: syntax and runtime errors, unused or undefined names and a few
statement-level slips. The layout is checked by `ruff format --check`. To run both before each commit, `prek install` (or `pre-commit install`) reads
`.pre-commit-config.yaml`, which pins the same Ruff version.

### Type check

```bash
uv sync --extra all-providers --extra mcp
uv run --extra all-providers --extra mcp --with ty==1.2.0 ty check
```

CI runs the same command in a `types` job over the modules listed under `[tool.ty.src]` in
`pyproject.toml`. For now it is a warning: findings show on the run and do not fail it. Add a
module to that list once its entry points are annotated.

### Where things are

- `src/qikly/` is the package. `cli.py` is the entry point, `mutation.py` and
  `mutation_score.py` plant and score faults, and `orchestrator/` runs the agents.
- `tests/` mirrors it. A change to behaviour needs a test that fails without it.
- `tools/release_check.py` and [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md) cover
  releases. Maintainers do the release, contributors do not need to.

To see how the parts fit before you change one, read the three design documents,
in this order:

1. [The case for it, and one repair end to end](docs/design_1_case_study.md)
2. [What was measured, and the results withdrawn](docs/design_2_performance.md)
3. [How it is built](docs/design_3_mechanism.md)

### Keep the command line small

qikly has about 75 long flags. Every new one costs the reader, the docs, the
Skill, the tests and, once released, compatibility. So a change that adds to the
command line has to say why nothing smaller works. This is how the maintainers
decide, so you can check it before you write the code.

**What counts as new surface**

- A new `--flag`.
- A new top-level mode: an option that runs on its own and is refused when
  combined with others (as `--bad-inputs` is).
- A new key on a mode that takes `key=value` words or a YAML file. This is the
  smallest kind of surface, but it still needs docs and a test.
- A changed meaning for something that exists: an exit code, a default, a JSON
  field, what a value of an option does. Treat this like a new flag, and prefer
  adding a new code, default or field to changing an old one.

**Try these in order, and stop at the first that fits**

1. **A key on a mode that already takes words or a YAML file.**
   `--bad-inputs`, `--find-candidates` and `--compare-checkouts` read their
   options through one shared reader (`src/qikly/cli_spec.py`). A new option
   there is a new key, documented in the mode's key table, not a new flag.
2. **A section or a field in an existing report**: the Markdown score report, the
   `--json` document (add a field, keep `schema` at 1 and additive), or a mode's
   console output.
3. **One more value for an option that exists**, in that option's own grammar.
4. **An extension of an existing option.** For example, a limit on supplied
   faults belongs on `--max-missed`, not on a second flag.
5. **A prototype outside the package** (a script in your own repository, with a
   measured result), for an idea that is new. Propose it in an issue first.

**When none of them fit,** a new flag or mode is fine. Put a "Surface" section in
the pull request that gives:

- the exact names you add (flags, modes, keys);
- for each of the five options above, one sentence on why it did not fit;
- whether it needs a model call or a key (prefer not), and the exit codes it can
  return;
- confirmation that behaviour for existing users is unchanged;
- the docs you updated: the README flag table, the GUIDE, a CHANGELOG line, and
  the Skill's command table plus its version if the Skill names the flag.

**Released or not**

- Surface that is only under "Unreleased" in the CHANGELOG can be renamed or
  removed at no cost. Ask a maintainer to do it before the release, not after.
- Once a release has shipped it, a change keeps the old name working as an alias
  for at least one release, with a CHANGELOG note.

**Shape**

- A mode refuses combination with other flags and exits 2, the way `--bad-inputs`
  does. It reports candidates and findings in its output and uses the existing
  exit codes (0 it ran, 1 it could not run, 2 bad arguments, 3 over a limit the
  caller set) and does not change their meaning.
- Name things for what they do. A name should not claim more than the tool
  establishes (for example, a comparison is not a verification).

A maintainer decides this at review and may ask you to reshape the change. The
first review comment usually says which of the five fits.

### Send the pull request

- One issue per pull request, and say which one it closes.
- Keep the change small. Several small pull requests are easier to review than
  one large one.
- The tests workflow must be green. It runs on every pull request.
- If an AI assistant helped write the change, say so in the description.
- Certify that the change is yours to give. Either sign off each commit with
  `git commit -s`, or write this line in the pull request description: "I certify
  the Developer Certificate of Origin for this pull request." Both mean the same
  thing, in plain words: you wrote the change, or you have the right to share it,
  under the project's licence (the [Developer Certificate of
  Origin](https://developercertificate.org/)). It does not transfer your
  copyright, and no automatic check enforces it. If you are not sure whether you
  can say it, tell us in the pull request and we will talk about it first.
- The maintainer reviews every pull request and merges it by hand. Nothing
  merges on its own.

Everyone taking part follows the [Code of Conduct](CODE_OF_CONDUCT.md).

## Credit

Every accepted task and every merged pull request is credited by name or
GitHub handle in the changelog entry for the release that ships it. You can also add the contributor badge to your
profile or README:

[![qikly task contributor](https://img.shields.io/badge/qikly-task_contributor-2b8f95)](https://qikly.com/?ref=contributor)

```markdown
[![qikly task contributor](https://img.shields.io/badge/qikly-task_contributor-2b8f95)](https://qikly.com/?ref=contributor)
```

Contributions are accepted under the project's
[Apache License 2.0](https://github.com/gal-a/qikly/blob/main/LICENSE).
Unless you state otherwise, anything you submit is licensed under those terms
(section 5 of the licence). You keep the copyright in what you wrote.
