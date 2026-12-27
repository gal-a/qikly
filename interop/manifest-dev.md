# Check a manifest-dev delivery with qikly

[Marketplace installation and shared rules](README.md)

Use this development integration for a new, self-contained Python module
called `candidate.py`. A private author derives cases from the agreement
before coding. Stock manifest-dev keeps every verification duty. qikly
compares the delivered file with those cases afterwards. A match covers
only the exercised inputs. A later disagreement cannot reverse completion
or prevent an earlier merge.

## What has been exercised

Disposable profiles on Claude Code 2.1.358 and Codex 0.180.0 installed
both plugins from a local copy of the marketplace. A companion-only test
update and removal left the original skills intact. A clean wheel ran
synthetic checks in Linux namespaces. On both CLIs the initial model
request included the selected skill's instructions. Ordinary prompts and
the retired dispatcher syntax included neither operation's instructions.

**Neither host has completed the model-driven workflow below.** Use synthetic inputs for development.
Do not rely on this integration for confidential work until the complete
host isolation and disclosure checks pass. In particular, a fresh
noninteractive Claude Code profile may decline shell or write access.
Codex must be able to start its own workspace sandbox inside Bubblewrap.
The development host denied this nested namespace. A disposable Linux
guest passed the same check with Codex 0.180.0. The console verifies a
temporary file write with the stock sandbox before starting a model.
A profile that cannot run the operation must stop. Do not relax access
settings to force a result.

## Private setup

Use a trusted Linux account with CPython 3.11 or later, Bubblewrap with
user namespaces, system Python, prlimit, a native Claude Code or Codex
executable and a local Ollama installation with a tool-capable model
already available. Use the Linux distribution layout tested with Ollama
0.40.26. The installation prefix must contain `bin/ollama` and the runtime
directory `lib/ollama` with its executable `llama-server` and libraries.
The console requests a 32,768-token context. Use a model and machine
that can handle it. Longer agreements or skill instructions may exceed it.

Use a clean system image. The sandbox exposes system files under `/usr`
except `/usr/local`, the selected binaries, the read-only Ollama runtime
directory, a dedicated read-only model store and the plugin for that role.
Keep private data out of these locations. The console does not download
a model, contact a remote provider or change access settings.

Install the [companion](README.md) at version 0.3.x and stock manifest-dev
16.0.0 in the chosen host's user profile. Enable the stock define, do and
figure-out skills. Use a qikly wheel containing `qikly.manifest_session`.
Check the package directly. Older builds may have the same version number.

```sh
python -m pip install /path/to/qikly-0.7.3-py3-none-any.whl
python -I -m qikly.manifest_session --help
```

Keep the owner terminal, definition, host profile and private state separate
from all agents with unrestricted tools. For each protected command, open
the console in the private terminal with your installed model name.

```sh
python -I -m qikly.manifest_session claude MODEL
```

Use `codex` in place of `claude` for Codex. The console requests approval
for the operation, inputs and local model sessions. They use local compute
with zero provider fees and no automatic retries. Review any retry as a new
request. Missing or incompatible tools, denied namespaces, disabled plugins
and missing observations stop protected use. Continue with ordinary
manifest-dev if you cannot provide the boundary.

## Four commands

Use the first command in your private planning session. Enter each subsequent
command in a fresh private console. Replace the example reference with the
filename stem of your saved definition. The console supplies the host with
a fresh home, isolated processes and an offline network namespace.

| Where | Claude Code | Codex |
| --- | --- | --- |
| Private planning | `/manifest-dev:define …` | `$manifest-dev:define …` |
| [Prepare](#prepare) | `/qikly-interop:manifest-prepare manifest-20261227-100000` | `$qikly-interop:manifest-prepare manifest-20261227-100000` |
| Separate coding assignment | `/manifest-dev:do manifest-20261227-100000` | `$manifest-dev:do manifest-20261227-100000` |
| [Evaluate](#evaluate) | `/qikly-interop:manifest-evaluate` | `$qikly-interop:manifest-evaluate` |

A normal chat has no protected service. The two companion skills need one
explicit request each. An unrelated request or the old dispatcher syntax
does not authorize either operation.

## Prepare

Use a private definition in the standard manifest-dev manifests directory.
Agree on a single callable such as `free_shipping(total)`. State its module,
inputs and decisions, including equality at any threshold. Specify local
delivery and only checks that can run in a fresh offline workspace.

The companion receives a reference. A separate private author gets the
definition without project files. Review the complete proposed execution
copy and private mapping in the owner terminal. Check every decision, method,
example and note. Only approve an exact copy that preserves all binding
meaning and withholds every private probe. The owner must judge meaning.
Structure checks alone cannot identify a secret repeated in ordinary prose.

A safe copy stays byte-identical. Changes require a private stock `/define`
amendment that produces the approved text exactly. An open question blocks
release. You can authorize isolated `figure-out` on the public question.
Resolve it with the owner through private `/define`, then prepare again.
Never infer an answer from code.

After approval, qikly freezes the task, cases, generated pytest suite,
environment and a separate obligation map. Preparation gives no authority
to code. Assign stock `/do` separately. Read its own report in the private
terminal. A process exit cannot establish completion. Known binding
violations still count during normal verification.

## Evaluate

The console resolves a single job and workspace or asks for a selection.
You can supply the reference after `manifest-evaluate`. Check the selected
workspace and revision before approval. The revision covers the current
regular file, including local edits. Only this file is evaluated. Each
candidate process receives its source, signature and one argument list.
The grader keeps expected answers and test source outside the namespace.

Read the observed and total case counts and the number of differences for
each gate. A zero total leaves the obligation to manifest-dev. A short
count means evidence is unavailable. Consider a code error, an unclear
specification and a faulty check before attributing a difference.

Enter only differing gate IDs you want to return. Leave the selection empty
to send nothing. Review the exact advice and approve private `/define` on
the pinned execution copy. The original stays private and unchanged.
The new definition starts from the approved copy. Previous private probes
stay with the old job. Changed claims, source or delivery require a
fresh review. Keep correct requirements when the code needs repair.
A changed agreement requires fresh preparation. No step repairs code,
adopts tests, publishes or authorizes another execution.

## Limits and recovery

- Use LF Markdown with standard numbered headings, single-line authority
  declarations and explicit gate kinds. Write public calls with positional
  Python literals and use the exact agreed signature for declarations.
  Unrecognized call expressions or missing public examples stop preparation.
- The task supports positional JSON arguments and exact JSON results
  (numbers, strings, booleans, arrays and objects). The candidate can use
  helpers, loops and imports from math, statistics, itertools, collections,
  string and re. Use a plain function signature without default arguments,
  variadic or keyword-only parameters. Annotations must resolve in the
  isolated module. Private attributes, dynamic code, printing, file access
  and non-JSON types such as tuples are unsupported. Unsupported calls
  give no evidence.
- Allow up to 32 distinct cases, 256 KiB per input file, 64 KiB per return,
  two CPU seconds, five wall seconds and 128 MiB per call. The console
  limits each host session to an hour. No model run is resumed automatically.
- The private account keeps records and delivered workspaces in
  `.qikly-manifest` under its home directory. The database accepts up to 256
  immutable records. Keep workspace disk usage within the account's quota.
  An interrupted assignment can leave an unregistered workspace. Never
  evaluate it as a delivery. Use a new assignment if needed.
- After interruption, verify the source and delivery before retrying.
  A frozen reference cannot be overwritten. Use a new definition reference
  after an agreement, adapter or evaluator change. To retire old jobs, stop
  all sessions and archive the entire private directory securely, including
  any deliveries you need. A new directory starts empty.

## Moving from the operator prototype

| Old entry point | Current action |
| --- | --- |
| `inspect`, `clarify`, `route prepare`, `prepare` | Use `manifest-prepare` with the private definition reference. |
| `code` | Assign stock `/do` in its own protected workspace. |
| `route evaluate`, `evaluate`, `select` | Use `manifest-evaluate` and select advice in the owner terminal. |

Archive old jobs privately. Existing operator IDs and results cannot
establish coverage under the new evaluator. Start a new agreement before
coding to obtain independent evidence. Testing an already known delivery
cannot establish that its checks were frozen before implementation.

## Lightweight verification for maintainers

Run these checks from the repository on Linux. They need no model weights,
provider credentials or virtual machine.

```sh
python -m pytest -q -rs tests/test_manifest_host_loading.py
python -m pytest -q -rs tests/test_manifest_interop.py
```

The first check uses each installed CLI inside Bubblewrap with a fresh
profile and a loopback server. It checks the initial request for the
selected skill, shared reference links and argument. The server returns
an error before any inference. The second check uses synthetic callers
and strace to verify the private operations and candidate execution.
A skip leaves that capability unverified.

Keep the full model-driven test on a separate machine that meets the
private setup requirements. Only a continuous run can show that the agent
follows the references, calls qikly and returns the chosen advice to
stock `/define`.
