---
name: manifest-prepare
description: 'Explicitly request private qikly checks before coding from one manifest-dev definition reference.'
argument-hint: '<manifest-reference>'
disable-model-invocation: true
---
Read [shared privacy rules](../BASELINE.md) and [manifest-dev](../references/manifest-dev.md)
relative to this skill. Stop if either is missing.

Require one valid reference. Ask for it if absent. Run `/qikly prepare REFERENCE`
with that literal reference. If the owner needs to settle a question, wait
for their private decision. Report a prepared handoff only on confirmed
success. Tell the owner to assign stock /do separately. Never start coding.
