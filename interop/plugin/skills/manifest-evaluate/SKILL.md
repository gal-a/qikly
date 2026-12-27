---
name: manifest-evaluate
description: 'Explicitly request advisory qikly findings on a delivered manifest-dev module after stock verification.'
argument-hint: '[manifest-reference]'
disable-model-invocation: true
---
Read [shared privacy rules](../BASELINE.md) and [manifest-dev](../references/manifest-dev.md)
relative to this skill. Stop if either is missing.

Run `/qikly evaluate` alone or append the single valid reference supplied.
If ambiguous, ask for the missing selection. If absent, direct the owner to
preparation. Give the revision and observed counts by public obligation.
Zero or incomplete observations leave evidence unavailable. A difference
can come from the implementation, specification or test. Invite the owner
to select findings in the private console for /define. Never repair code,
change a requirement or reverse completion.
