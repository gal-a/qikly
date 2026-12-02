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
- If no Python line under the path changed, or the changed lines hold nothing
  qikly can change, it says so and runs no tests.
- Lines you only deleted hold nothing to plant a fault in.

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
- Missed faults leave the check green. It turns red when qikly cannot score.

To act on a question, run the same score on your own machine, then
`qikly --scaffold` as the comment says. `--scaffold` does not rewrite a task
file that already exists: add new questions to it by hand.

## Exit codes and `--max-missed`

| Code | Meaning |
|---|---|
| 0 | Scored, or nothing to score. Misses do not change this |
| 1 | Could not score, for example the tests fail before any fault is planted |
| 2 | The command needs correcting |
| 3 | More faults were missed than `--max-missed N` allows |
| 130 | Stopped from the keyboard before anything was planted |

`--max-missed 0` fails on any miss. Some planted faults behave exactly like the
original code, so no test can catch them. Run it as advice first.

On GitHub a failed check does not block a merge by itself. To block one, require
the `score` check in your branch rules, and delete the `paths` filter from the
workflow: a pull request the filter skips never reports the check, so it could
not be merged.

## `--json`

`qikly --score ... --json` prints one JSON document on stdout; everything else
goes to stderr. A command that is not valid, such as `--changed-since` without
`--score`, prints no JSON. When qikly cannot find any tests it exits 2 and still
prints a `not_scored` document with the reason.

| Field | What it holds |
|---|---|
| `status` | `scored`, `nothing_changed` or `not_scored` |
| `reason` | Why there is no score, otherwise `null` |
| `planted`, `caught`, `missed` | Counts of faults |
| `misses` | `file`, `line`, `change` and `family` for each |
| `questions` | `file`, `line`, `function`, `code`, `question` and `options` |
| `never_ran` | Scored files the tests did not run |
| `unverified` | `true` if qikly could not confirm the tests ran this code |
| `report` | The path of the full Markdown report |
| `comment` | Markdown ready to post on a pull request |
| `schema` | `1`; it changes if a field changes meaning |

The output quotes lines of your code, so treat it as you treat the code.
