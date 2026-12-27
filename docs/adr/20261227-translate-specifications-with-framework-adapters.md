# ADR: Translate specifications with framework adapters

## Status
Accepted

## Area
Interoperability

## Decided by
The user

## Context

A developer using manifest-dev wants qikly to check a delivery independently
while keeping the agreement in the document that `/define` produced. That
document can contain a binding product decision, a test example and a
documentation obligation in the same section.

The [qikly document importer](../../src/qikly/criteria_import.py) understands
lists, acceptance criteria sections and Gherkin scenarios. On the shipping
example in [the interop tests](../../tests/test_manifest_interop.py), it
picked up the bullets under Intent and Notes and missed the numbered gates.
Even a parser that finds every gate cannot always tell whether an example
settles a product decision. If equality at a shipping threshold is specified
only in a check, removing that check can leave the developer guessing.

## Decision

Give each supported framework a qikly-interop adapter. The source framework
owns its specification and decides when the work is complete. The adapter
owns format compatibility and translation in both directions. qikly core owns
private test preparation, isolation, execution and evidence. The skills
coordinate those operations using authorized references and public summaries.

For manifest-dev the workflow is as follows.

1. `manifest-prepare` passes a reference to the private `/define` result.
   The adapter reads the document inside trusted preparation. It extracts
   explicit structure deterministically and retains the original. It produces
   a native qikly task for the testable behavior and accounts for obligations
   left to manifest-dev in a [private validation manifest](20261227-keep-validation-mappings-out-of-task-yaml.md).
2. A private author separates decisions from derived checks before seeing
   any implementation. Keep the inclusive threshold in the public agreement.
   Withhold independently chosen probes. If the rule is ambiguous, ask the
   owner a public question, using `figure-out` when helpful. A necessary
   change to the execution copy goes through authorized `/define` amendment.
3. A separately assigned, isolated `/do` receives the complete execution copy
   and retains all its verification duties. qikly freezes its checks before
   this handoff.
4. `manifest-evaluate` requests evaluation of the selected delivery. The
   adapter maps findings to public obligations. Only owner-selected findings
   go back to `/define` as advisory input. A disagreement alone grants no
   authority to alter a requirement or reverse completion.

Use the source document for export. Preserve an unchanged, approved execution
copy byte for byte. For an authorized change, preserve unrelated content.
Stop the protected handoff when the adapter cannot account for an obligation
or determine how to interpret the format. Leave ordinary manifest-dev usable.

## Alternatives Considered

- **Extend the generic importer.** This puts each framework's grammar,
  authority rules and amendment conventions in qikly core.
- **Let a skill translate the whole document.** This exposes private material
  to the wrapper and makes preservation depend on a model following prose.
- **Rebuild the source document from task YAML.** Different obligations can
  produce the same task. Reconstruction would have to invent the missing ones.

## Consequences

### Positive
- Another framework can reuse the evaluator without adopting manifest-dev's
  vocabulary or changing qikly's task format.
- A correct public rule survives a faulty implementation or a mistaken test.

### Negative
- Each adapter needs a maintainer, representative upstream documents and
  explicit compatibility checks. Unsupported changes can delay protected use.
- Semantic ambiguity still needs a decision from the owner.

## Enforced by

Partly. [The interop tests](../../tests/test_manifest_interop.py) check
declared substitutions and stale selections. Full enforcement needs fixtures
from stock `/define`, including equivalent formatting and incompatible
structures, and an installed workflow that exercises both skills, isolated
`/do` and selective amendment. A private author must still judge meaning.

## Revisit when

A supported framework publishes a stable import and amendment interface.
Check its contract against the adapter fixtures before retiring local parsing.

## Source

- [qikly task file reference](../TASK_FILE_REFERENCE.md)
- [manifest-dev integration proposal and operator workflow](https://github.com/gal-a/qikly/pull/218)
