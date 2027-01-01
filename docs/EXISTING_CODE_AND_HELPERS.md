# Pointing qikly at code you already have

What qikly can see, what it can change, and what happens when the defect turns
out to be somewhere it may not write. Split out of [FAQ.md](FAQ.md) because the
answer outgrew a FAQ entry.

The YAML for everything below is in
[TASK_FILE_REFERENCE.md](TASK_FILE_REFERENCE.md); this page is the reasoning.

## qikly does not go looking for your code

There is no discovery step. qikly does not scan your repository and work out
what is available, so it will not find your driver or parser classes on its
own. What the test-writing agent targets is what the task file's `interface`
block declares, plus the requirements and the acceptance criteria. You describe
the surface.

Two things make that less manual than it sounds:

- **`qikly --scaffold path/to/module.py`** reads the real signatures out of a
  file you point it at and writes the `interface` block for you.
- **`seed.implementation`** points the run at code you already have, and
  **`seed.tests`** keeps a suite you already trust, per stage, so the loop
  repairs code against your tests rather than against generated ones.

## Can the tests import my other classes once they exist?

Yes, with one condition. Each stage runs as `python -m pytest` from your
project root, which puts the project root on `sys.path`. So a package sitting
at the project root, or one installed into the same virtualenv, imports
normally from both the generated tests and the generated implementation.

A package in a subdirectory that is not on the path does not. The run stops
with `no test ran: the module could not be imported`, and no amount of
iterating fixes it because the problem is the path rather than the code. Put
the directory on `PYTHONPATH`, or `pip install -e .` your own package.

## What it can read, and what it can change, are decided by the seed

`seed.implementation` takes a directory as well as a file. A directory is
treated as a package: it is copied in under its own name and becomes
importable by that name, so `from mypkg.money import to_cents` resolves as it
does in your own tree.

| | Inside the seed | Outside it |
|---|---|---|
| Imports at runtime | Yes | Yes, if on `sys.path` as above |
| The coding agent **sees the source** | Yes | No. It reasons about them from their behaviour |
| The coding agent **may write** to them | Yes | No |

**The seed is the boundary you choose, and that is deliberate.** qikly does not
follow your imports and decide for itself which of your files an agent may
rewrite: the transitive closure of a real package has no natural edge, and "it
rewrote a shared module I never named" is a worse outcome than naming a folder.
So put inside the seed what you want worked on, and leave a vendor library, or
a large shared module you do not want touched, outside it.

## When the defect is outside the seed

A test that fails because your `utils.py` is wrong does fail, correctly, which
is the point. But the agent cannot patch a file outside the seed, so left to
itself it would either stop without converging or change a module it does own
to work around a defect that is somewhere else.

From 0.5.5 a run says which of those happened, rather than leaving you to infer
it from a patch history:

- **At the start**, if the task's module imports anything local it may not
  write, one line names those files. It is information, not a warning: they
  import and run normally, and most of the time they are fine.
- **When a run stops without converging**, the message names the file instead
  of ending at "exceeded 10 attempts".
- **When a run passes but a failure along the way was traced into one of those
  files**, it says so, because a green suite reached that way may be green
  because the code was bent around a defect that is still there. **This is the
  one worth reading twice.**

**Nothing here stops or slows a run.** A project with shared helpers is normal,
and runs in one converge exactly as before. The guard only speaks up.

If it was not what you wanted, the fix is usually one line: seed the package
that holds `utils.py` instead of the single module.

## `--score` has no such limit

It neither writes code nor calls a model. Point it at a package and it plants
faults throughout it, helpers included, and tells you which ones your suite
noticed. No task file, no seed, nothing of yours modified.

## Faults of your own: `--extra-faults`

The built-in faults are mechanical. They will not use the wrong variable, treat
seconds as milliseconds or do two steps in the wrong order. You can write those,
or ask your coding agent to, and qikly runs them:

```
qikly --score pricing.py --with-tests tests/ --extra-faults faults.jsonl
```

There is an [example file](examples/pricing/faults.jsonl) for the pricing
example: from [examples/pricing/](examples/pricing/), with qikly's source
checked out, run
`qikly --score pricing.py --with-tests tests/ --extra-faults faults.jsonl`.

The file has one JSON object per line:

```json
{"file": "pricing.py", "original": "days * rate", "replacement": "rate", "why": "forgets the days"}
```

- `file` is a path from where you run the command, and must be one of the files
  being scored.
- `original` must appear exactly once in it. Include more of the line if not.
- A line that cannot be planted is refused with its reason, before your tests
  run: not valid JSON or a missing field, not a file being scored, not found,
  found more than once, does not compile, changes only comments, repeated,
  marked to skip, a character the file's encoding cannot hold, or past the
  limit of 200 faults.
- Your faults are counted apart. The built-in score is the same with the file or
  without it, and `--max-missed N` counts only built-in misses.
- A fault that stops the tests from loading counts as caught, as the built-in faults do, and the report says how many of the caught faults did so. If pytest fails for a reason the change did not cause, the fault is left out of both counts.
- With `--changed-since REF`, the span of `original` must include a changed
  line. A fault outside the diff is refused. An eligible fault still runs
  when there are no built-in faults on the changed lines.
- With `--json`, the [`extra` field](SCORE_PULL_REQUESTS.md#--json) holds
  your results separately, including refusals. Both flags can be used together.

**The replacements are code that gets run**, as your tests are. Read a file you
did not write before using it, and never take one from an untrusted pull request
in a workflow that has secrets.

A miss is a question, not a verdict: your fault may change nothing a test could
see. And if the agent that wrote the code also writes the faults, they may share
its blind spots, so keep the built-in ones in view.

### Require every supplied fault in CI

To check only the faults in your file, run

```bash
qikly --score pricing.py --with-tests tests/ --extra-faults faults.jsonl --max-missed extra=0 --json
```

Every nonblank line must plant a fault in a file the tests ran. To confirm
a fault, a test that passed on the untouched code must fail during its call.
Any setup or teardown error observed in that run disqualifies the fault.
A timeout, import failure, strict XPASS or missing evidence also leaves it
unconfirmed.

**Test order matters.** For each fault, pytest stops at the first failure
or error (`-x`). If a fixture fails first, the fault stays unconfirmed. If a
test assertion fails first, it can confirm the same fault before pytest
reaches the broken fixture in a later test.

A missing or empty file, a refused line (including one outside
`--changed-since`) or a failing baseline fails the check. Use the
[exit code](SCORE_PULL_REQUESTS.md#exit-codes-and---max-missed) for CI.
The ordinary score can count an unconfirmed fault as caught. Even a
confirmed failure can have an unexpected cause.

Use `--max-missed 2,extra=0` to allow up to two built-in misses and require
confirmation for every supplied fault. In this form, `--score-mutants 0`
keeps the automatic built-in sample and `--score-recheck` rechecks only
built-in catches. Omit built-in sampling options with `--max-missed extra=0`.

See [how to check that values survive an import](examples/value-preservation.md)
for a worked example where two distinct customer IDs round to the same number.

## One thing worth knowing before you start

The loop reruns pytest on every iteration, so it suits the deterministic layer
best. Protocol parsing is a good fit: bytes in, structured records out, driven
from recorded captures. Code talking to live hardware is better left behind the
test doubles you already have, because a suite that needs a rig attached is a
suite the loop cannot rerun freely.
