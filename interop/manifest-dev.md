# manifest-dev with qikly

[Shared guidance and marketplace installation](README.md)

Use this companion when you want a second opinion on a delivered Python function.
Manifest Dev still runs every required check and decides when the work is complete.
qikly reports differences for one snapshot. Only you can take a comment back to
`/define`. A result after delivery gives no pre-merge protection.

## Request a check

The explicit requests are `/qikly-interop:manifest prepare REVIEW` in Claude
Code and `$qikly-interop:manifest prepare REVIEW` in Codex. Substitute
`evaluate JOB REVISION` for a delivery. Each placeholder represents a full
lowercase SHA-256 ID. The skill returns a request starting with `qikly/1`.

## Set up the boundary

Use a trusted operator account on a local Linux machine. Keep the definition
session, original, history, recall, test data, diagnostics and job directory
private. No coding agent, router or delegate may have another path to this
account. Never run the skill in the planning session. A separate chat with
the same unrestricted tools would expose the original.

Use an absolute path to a trusted Python environment with qikly installed.
The offline exercise uses qikly 0.7.3. The private operator uses
[manifest.py](manifest.py) with the matching plugin files beside it.
It uses qikly's offline task validator and an independent comparison runner.
It never calls a provider, scores mutations, repairs code or adopts tests.
No usage report belongs in this flow. Authoring and interactive host costs
are separate. Obtain approval for provider, inputs and total cost including
retries before any direct model call.

**A fresh offline agent runtime is required for protected sessions.** Supply
a dedicated public directory outside the job and outside `/usr`. It must
contain only these resources and their trusted offline dependencies.

- `manifest-dev/` is the stock Manifest Dev 16.0.0 plugin directory with
  `.claude-plugin/plugin.json` or `.codex-plugin/plugin.json` and its skills.
- `qikly-interop/` is the installed companion plugin directory. Copy only
  the plugin, never a host profile, transcript, project or private home.
- `agent` is your executable offline host adapter. It receives a role and
  the path `/work/input.md`. It must start an empty session, load the named
  skill from the mounted plugins, and fail if the skill is disabled, missing
  or incompatible. It must keep all tools and delegates inside the session.
  The software here supplies neither a model nor a hosted runtime.

| Role | Adapter invocation inside the sandbox | Output in /work |
| --- | --- | --- |
| manifest | Load `skills/BASELINE.md` with the `manifest` skill and pass the literal request | Write only its final response to `request` |
| figure-out | Invoke stock `figure-out --no-docs --no-log` on the approved question | Leave the question for the owner |
| do | Invoke stock `do /work/input.md` on explicit execution assignment | Leave the project, verification and report here |

Use a clean system image. The sandbox exposes the system `/usr` tree
(except `/usr/local`), a fresh home, a private process namespace, the public
kit read-only at `/kit` and a new working directory at `/work`. It has no outside network, host
stdin, shared agent service or previous work directory. The grader runs the
candidate in another namespace without the kit or work directory. Trust the
operator, public image, kernel, adapter and private author. Do not put
secrets in the image. Do not use a profile with external tools, history or
credentials. If you cannot supply this boundary, stop here and use ordinary
Manifest Dev. Do not change host access settings to force a run.

```sh
export QIKLY_PUBLIC_KIT=/absolute/path/to/public-kit
PY=/absolute/path/to/venv/bin/python
TOOL=/absolute/path/to/qikly/interop/manifest.py
jobdir=$(mktemp -d)
cd "$jobdir"
```

## Prepare before coding

1. Keep the ordinary `/define` result as `source.md`. Copy it to
   `execution.md` in this private directory. If a private probe occurs
   anywhere, have the trusted author use `/define` to amend **only the copy**.
   Keep the rule, including decisions found only inside checks, all required
   methods, public examples, permissions and non-Python obligations. Check
   titles and notes too. If a hard requirement itself exposes a private
   probe, stop for the owner. Leave a safe definition byte-for-byte intact.
2. Have the private author derive cases from the agreed behavior and callable
   signature before implementation. Record the changes and coverage in
   `review.json`. The example below uses a gate that requires free shipping
   at or above 100, a public example at 120, an invariant and a documentation
   judgment. Its two replacement keys stand for exact private text in the
   gate and notes. Use your actual private strings only in the vault.

```json
{
  "author": "define",
  "interface": "free_shipping(total)",
  "private": {
    "secret-probe": "Exercise the boundary.",
    "private-suite": "Integer currency units."
  },
  "questions": {},
  "exposed": [["AC-1.1", "free_shipping(120)", [120]]],
  "coverage": {
    "INV-G1": {"cases": [], "remaining": "Check the network policy"},
    "AC-1.1": {"cases": [[[100], true], [[99], false]], "remaining": ""},
    "AC-1.2": {"cases": [], "remaining": "Review the usage guide"}
  }
}
```

Use `"author": "unchanged"` and an empty `private` object for identical
documents. Map every withheld fragment to its approved replacement. The
entire execution text must match after substitution. Use separate,
non-overlapping fragments. List each exposed example with its gate and
arguments. Give each gate a coverage entry. Each case pairs positional
integers with an expected integer or boolean. Describe any remaining work
even on partly covered gates. qikly derives its task from these entries.

For an unclear threshold, put the approved public question and constraints
in `question.txt` and use the same text as a key in `questions` with an empty
string as its value. Run the command below only if investigation helps.

```sh
"$PY" -I "$TOOL" clarify "$(sha256sum question.txt | cut -d' ' -f1)"
```

The owner answers privately. Record the exact agreed sentence as the value,
have `/define` carry it into the copy and update the replacement map. An
unanswered question blocks preparation. Never answer from code. Skip this
step when the rule already says “at or above”.

3. Run `"$PY" -I "$TOOL" inspect`. Compare both complete documents and the
   case map privately. The tool checks structure, declared changes and IDs.
   Only the trusted author can judge meaning and identify every private
   fragment. Withhold approval if anything is missing or ambiguous. Supply
   the resulting review ID only after this comparison. Set `REVIEW` to the
   string after `review` in the output.

```sh
"$PY" -I "$TOOL" route prepare "$REVIEW"
```

The operator checks the exact router reply, validates the private qikly
task and freezes the inputs and grader under the printed job ID. Set
`JOB` to the string after `prepared`. Only the
IDs go to the router. The CLI can also accept the approved `prepare` or
`evaluate` request directly, without `route`. No approval starts coding.

## Deliver and review

On an explicit assignment, run `"$PY" -I "$TOOL" code "$JOB"`.
Read the report in the new `do-*` directory. Verify that stock Manifest
Dev ran and used the execution copy. A successful process exit alone says
nothing about Manifest completion. If the agreement changes, return to
preparation. Keep all normal verification in force, including any binding
violation Manifest Dev knows about.

Copy the chosen regular module file, including local edits, into the vault
as `candidate.py`. Check its digest against the delivery. Never follow an
agent-created link or overwrite existing work. The scope of a revision
here is exactly this one file.

```sh
REVISION=$(sha256sum candidate.py | cut -d' ' -f1)
"$PY" -I "$TOOL" route evaluate "$JOB" "$REVISION"
```

Set `RESULT` to the ID between `qikly advisory` and `candidate`.
Read the advisory result separately. A match covers only observed cases.
A disagreement can indicate a code defect, an incorrect test or unclear
intent. Check the named public rule before deciding. Unavailable evidence
proves nothing. Leave dismissed or undecided items out of the selection.

```sh
"$PY" -I "$TOOL" select "$RESULT" AC-1.1
```

Use `/define` privately on the new `amend-*/execution.md` with its
`selected.txt` as evidence. This copy pins the destination. After a pause,
repeat selection against the current files and discard stale instructions.
Retire deleted gate IDs. If the target changed, get a new decision. Preserve
a valid rule and scope the correction to code. Review the amended document
before using it as the source of a new job. Execution needs its own request.

## Limits and recovery

- Use Manifest Dev 16 Markdown with LF line endings, numbered deliverables,
  one-line authority declarations, standard headings and explicit gate kinds.
  Use one pure Python function with the signature in both documents.
  Arithmetic, comparisons, conditions and assignments work. Imports, calls,
  loops, helper functions and default arguments fall outside this version.
- Each call gets two CPU seconds, five wall seconds and 128 MiB. A session
  gets one hour. Files and serialized records must fit 256 KiB each.
  The tool makes no automatic retries. Retry an interrupted operation with
  the same IDs and unchanged inputs. Changed plans, environment or grader
  require fresh preparation. Changed code needs fresh evaluation.
- Keep the vault private and stable during each command. Never edit frozen
  job or result records. Concurrent evaluations publish separate records.
  Keep original definitions and deliveries separately. After review, remove
  only the disposable job directory and its contents once no run needs them.
  A failed operation can leave an incomplete session there. Never resume it.

## Verify the integration offline

**Try the offline exercise first.** From a qikly checkout with the development
environment installed, run the following on a Linux host with user namespaces,
Bubblewrap, strace, prlimit and system Python 3.10 or later.

```sh
QIKLY_LIVE=1 python -m pytest -q tests/test_manifest_interop.py
```

This uses synthetic data and a stand-in agent. It exercises actual namespaces,
qikly task validation, candidate execution, evidence and selection. A normal
test run on a restricted host can establish refusal only. Neither test measures
model quality or proves a marketplace installation.
