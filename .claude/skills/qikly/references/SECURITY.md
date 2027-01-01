# Review a security finding and prepare a private report

Work on an authorized checkout. Record the revision, Python version and
expected behavior. Keep the evidence private. Use a disposable environment
without credentials or access to shared caches for any tests you run.

## 1. Sweep the trust boundaries

Start with state one run writes and another reads. Treat caches, committed
files, directories restored by CI and environment variables that select
storage as untrusted inputs. Three of eight confirmed findings in the
retrospective involved this boundary. Record who can write the state and
which user or CI job later trusts it.

Check `qikly --help` first. If it lists `--audit`, run `qikly --audit PROJECT`
for static candidates. Otherwise work from the review notes and code.
For each candidate, identify the public caller and the operation that
consumes the input (the sink). A match alone says nothing about reachability.

- Treat Python source assembled from `repr` or `str` and then imported or
  executed as an evaluation sink. This includes generated tests and lambda
  source read again after import. A syntax check cannot establish that the
  code is safe. Prefer keeping runtime values as data.
- Check both bounds on age when expiry uses a parsed timestamp. A negative
  age can keep a future-dated entry fresh indefinitely in practice. Reject
  malformed dates and treat future entries as expired. Clamping a negative
  age to zero still accepts the entry.

## 2. Probe with a control

If the installed command supports `probes=auto`, review the checks before
opting in with `qikly --audit PROJECT probes=auto`. They run with your
permissions. These deterministic checks use fixed library examples.
A result describes the library call alone. Record skipped, unsupported and
failed checks separately. None establishes what the project does.

## 3. Verify the project behavior

Use an existing safe reproduction or a harmless fixture through the real
public interface. Compare with a nearby valid case. For cached state,
repeat the read in a fresh process. Record the expected and observed
results, including relevant byte counts, elapsed time or peak memory.
Mark any untested delivery assumption explicitly.

## 4. Refute before reporting

Look for validation and limits on the actual path. Quote the cap and cite
`file:line`. If there is no cap, cite the operation and the range you checked.
For example, a `BUFFER_SIZE` check rejected an oversized request before
allocation, ruling out the claimed memory exhaustion on that path. For
decompression, check whether the limit applies to expanded bytes before
allocation. A size check after allocation cannot bound peak memory.

## 5. Regress both the project and the audit tool

Give every confirmed finding a known-answer scanner or probe test. Use a
small synthetic fixture and assert the expected classification or result.
Include a guarded case so a tool that flags everything cannot pass.

Keep a separate pytest regression for the project's promised behavior.
When a fix exists, put the same tests in both trusted checkouts and adapt
this example to the module and node IDs under review.

```bash
qikly --compare-checkouts base=../before patch=../after module=store \
  control=tests/test_store.py::test_fresh_entry \
  trigger=tests/test_store.py::test_future_entry_expires
```

The control must pass on both. Check that the trigger fails for the reported
reason on the base and passes with the fix. Record missing evidence if there
is no patch yet.

## 6. Report privately

Follow the project's security policy. Give each finding its own section
with the affected revision, rule, required access, reproduction steps,
measurements, cap check, regression result and proposed fix. Rate severity
by reachability and impact. For equal impact, a verified path through
shared CI state or a dependency upgrade outranks a direct caller that
already needs equivalent access.

From a qikly clone, `python tools/disclosure_kit.py check OWNER/REPO` checks
reporting options. File owners and recent committers are leads only. Verify
the private channel before sharing details. Preview documents with `scrub`,
review the output for remaining sensitive data, then use `email` with the
approved text. It prints a draft and a list of attachments. It sends nothing.

## Provider note

The scan and probes need no model. OpenAI may reject briefs containing
exploit payloads. Keep any authorized brief to reviewed scanner output and
safe reproduction steps. Omit payloads, private paths and credentials.
If a provider declines, continue the checks locally without a model.
