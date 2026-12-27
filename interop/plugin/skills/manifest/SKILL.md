---
name: manifest
description: 'Route explicit qikly-interop requests for manifest-dev definitions and deliveries. Leave ordinary manifest-dev and qikly sessions alone.'
disable-model-invocation: true
---

# manifest-dev

Apply the [shared rules](../BASELINE.md). If they are absent from context,
read only that bundled file relative to this skill. If unavailable, stop
and ask the operator to refresh the plugin.

Accept exactly one request from the operator.

- `prepare REVIEW` freezes checks for the reviewed definition.
- `evaluate JOB REVISION` checks the selected delivery against the frozen job.

For any other input reply only “Use prepare REVIEW or evaluate JOB REVISION
with IDs from the private operator. Ordinary manifest-dev remains available.”
