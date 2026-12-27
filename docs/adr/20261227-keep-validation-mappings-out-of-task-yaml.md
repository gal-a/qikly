# ADR: Keep validation mappings out of task YAML

## Status
Accepted

## Area
Interoperability

## Decided by
The user

## Context

Two different agreements can yield an identical qikly task. In the
[shipping example](../../tests/test_manifest_interop.py), changing a gate
from a binding rule to a working assumption left the generated task
unchanged. So did changing a documentation obligation. A task alone cannot
tell us whether a finding still belongs to the agreement under review.

There is also a disclosure risk. In qikly 0.7.3, a synthetic marker in a
top-level `interop` field passed [task validation](../../src/qikly/validate.py)
and appeared in both views produced by [`qikly --explain`](../../src/qikly/explain.py).
The criteria were successfully withheld. The extra field survived because
[the coding prompt filter](../../src/qikly/agent_api/agent_interface.py)
removes the criteria block and designated question text. Arbitrary fields
have no privacy guarantee.

## Decision

Keep the native task schema unchanged. Store the relationship between the
source agreement and the evidence in a separate, private validation manifest.
The [framework adapter](20261227-translate-specifications-with-framework-adapters.md) owns the source-specific
mapping. qikly core supplies the identities of the frozen task, tests,
fixtures, evaluator and observed run. The private manifest stays outside
agent-visible files, prompts, logs and tool responses.

The mapping must let a trusted evaluator answer three questions.

| Question | Information to retain privately |
| --- | --- |
| Which agreement? | Adapter and format version, source and execution revisions, and references to the preserved documents. |
| Which obligation? | Source identity, authority, gate kind, stable links to requirements and criteria, and work outside qikly's coverage. |
| Which observation? | Frozen task and suite identities, the mapping from each generation batch to its criteria, and a separate result bound to the exact delivery and execution environment. |

Freeze the mapping before coding. Keep later results separate so evaluating
another delivery cannot change what was agreed. A reference identifies an
artifact. Access requires separate authorization.

For example, one shipping rule can have two independent checks. If each
appears first in a different batch, both generated tests may cite criterion
1. Resolve each citation within its own frozen batch. A skipped question can
also shift list positions. Preserve the correspondence through filtering.
Treat [test annotations](../../src/qikly/traceability.py) as statements of
intent. Report execution only from observed evidence.

Before sending a selected finding back, verify the agreement, delivery and
target claim again. A deleted or reused gate ID, a changed authority or an
ambiguous mapping blocks that transfer. Return only the approved public
issue, scope and revision. Keep private examples and test source private.

## Alternatives Considered

- **Put structured IDs inside requirements or criteria.** The validator
  expects text items. Changing their shape would affect existing consumers.
- **Add a metadata section to task YAML.** Even a valid task can expose that
  section to the coding agent.
- **Match by position or wording.** Batching, filtering, repeated text and
  edits can silently move a finding to another claim.

## Consequences

### Positive
- Existing tasks and generators remain usable. Framework-specific authority
  and amendment details stay with the adapter.
- A source-only change can invalidate stale feedback even when the testable
  behavior has the same representation.

### Negative
- The private record needs protected storage, version checks and cleanup.
  Losing it prevents reliable attribution and can require fresh preparation.

## Enforced by

Partly. [Withholding tests](../../tests/test_withholding.py) cover the
criteria block and [traceability tests](../../tests/test_traceability.py)
cover positional annotations. The adapter still needs regression tests for
private markers in every agent view, repeated batch positions, skipped
questions and an authority-only edit that invalidates a selection while
leaving task YAML unchanged.

## Revisit when

The [native task contract](../TASK_FILE_REFERENCE.md) supports stable
identities across filtering and batching and provides an enforced private
metadata channel. Verify both properties before moving any mapping into it.

## Source

- [Task projection and finding selection in the operator prototype](https://github.com/gal-a/qikly/blob/1cc9a2bc9d839afe4e13d14437a0cfef09952966/interop/manifest.py)
- [Criteria batching](../../src/qikly/agent_api/agent_interface.py) and [question filtering](../../src/qikly/score_questions.py)
