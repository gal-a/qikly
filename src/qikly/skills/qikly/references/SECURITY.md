# Review a security finding and prepare a private report

Work on an authorized checkout. Record the revision, Python version and
expected behavior. Keep the evidence private. Use a disposable environment
without credentials or access to shared caches for any tests you run.

## 1. Sweep the trust boundaries

Start with state one run writes and another reads. Treat caches, committed
files, directories restored by CI and environment variables that select
storage as untrusted inputs. Record who can write the state and which
user or CI job later trusts it.

For a cache or bundle, record who creates the directory and who can change
it later. Check the owner and permissions of the directory itself and its
parents. Keep names and versions within their intended path components and
subdirectories within the storage root.

Run `qikly --audit PROJECT` for static candidates, adding `--json` for the
report as data. On older installations
without `--audit`, work from the review notes and code.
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
- Before reuse, check the stored content against the expected source and
  revision from trusted settings. For Git, include the effective remote and
  any local configuration that can run commands.

Before choosing test targets for a concrete finding, it helps to know who
else shares the behavior. Start with a source search for the symbol.

Optionally, a call-graph tool such as Graphify can list other callers and
inheritors, which helps when a finding sits in a shared operation or base
class. This approach was checked with Graphify 0.9.138
(https://github.com/Graphify-Labs/graphify). Treat any such tool as a way to
navigate, not as evidence:

- Build the graph fresh from the revision under review. A `graph.json` that
  already sits in the checkout is committed state, so treat it as untrusted and
  possibly stale, as in section 1.
- Use the tool's own commands for callers and paths, and check their names
  against its documentation for the version you installed.
- Check each inheritor and consumer in the current source, including
  registrations a graph may miss.
- Take the confirmed callers to `references/GENERATE.md`. Start with the
  smallest real workflow and check what the next component or user receives.
  Derive requirements and expected results independently of the graph.

## 2. Probe with a control

Choose a small, harmless fixture and a nearby valid control. State what
each should do according to the project's contract. Pick an observable
result that would distinguish the suspected problem from a setup error.
Keep both cases local and use synthetic data.

## 3. Verify the project behavior

Run both cases through the public interface and compare their results.
For cached state, repeat the read in a fresh process. Compare a valid
entry with one whose metadata is missing or malformed. Record separately
what the next reader accepts and what cleanup removes. Record expected and
observed results, including byte counts, elapsed time or peak memory.
Mark any untested delivery assumption explicitly.

## 4. Refute before reporting

Look for validation and limits on the actual path. Quote the cap and cite
`file:line`. If there is no cap, cite the operation and the range you checked.
For example, a `BUFFER_SIZE` check rejected an oversized request before
allocation, ruling out the claimed memory exhaustion on that path. For
decompression, check whether the limit applies to expanded bytes before
allocation. A size check after allocation cannot bound peak memory.
A check at creation applies to reuse only if it still protects the later
read. Distinguish access to create a directory from access to change an
existing one.

## 5. Regress both the project and the audit tool

Give every confirmed finding a known-answer scanner or probe test. Use a
small synthetic fixture and assert the expected classification or result.
Include a guarded case so a tool that flags everything cannot pass.

Keep a separate pytest regression for the project's promised behavior.
When a fix exists, run the same pytest cases in both trusted checkouts.
The control must pass on both. Check that the trigger fails for the reported
reason on the base and passes with the fix. If your installed `qikly --help`
shows `--check-tests` taking `base=` and `patch=` words, you can use it to
repeat the comparison.
Record missing evidence if there is no patch yet.

## 6. Report privately

Follow the project's security policy.

- Before sending anything, ask the user to approve the recipients, final
  text and attachments.
- If there is no private channel, ask for one without posting exploit details
  or other sensitive evidence publicly.
- Disclose AI assistance when the project or reporting policy requires it.
- Cite a CVE ID only if assigned. Give a CVSS score only if you can justify
  the vector and version.

Give each finding its own section with the affected revision, rule,
required access, reproduction steps,
measurements, cap check, regression result and proposed fix. Rate severity
by reachability and impact. For equal impact, a verified path through
shared CI state or a dependency upgrade outranks a direct caller that
already needs equivalent access.

Keep each project's evidence separate. Carry the question to the next
review and establish access and impact there independently.

From a qikly clone, `python tools/disclosure_kit.py check OWNER/REPO` checks
reporting options. File owners and recent commit authors are leads only. Verify
the private channel before sharing details. Preview documents with `scrub`,
which masks common credentials, emails and usernames in home directories.
It leaves temporary paths and filenames visible. Compare the preview with
the original. Check for missed secrets, especially short words after colons
and values that look like code. Confirm that the evidence and
AI disclosures remain accurate. Use `email` with the approved text and
optional `--cc`. It prints a draft and a list of attachments. It sends nothing.

## Provider note

The static scan and local tests need no model. Keep any authorized brief
to reviewed scanner output and safe reproduction steps. Omit payloads,
private paths and credentials.
