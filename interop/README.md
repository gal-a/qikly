# qikly-interop

Use this optional plugin to prepare independent checks before coding and
review one delivery afterwards. Your usual workflow decides completion.
You decide which findings to return.

## Choose a workflow

| Harness | Before coding | After delivery |
| --- | --- | --- |
| [manifest-dev](manifest-dev.md) | [manifest-prepare](manifest-dev.md#prepare) | [manifest-evaluate](manifest-dev.md#evaluate) |

The two skills share [privacy rules](plugin/skills/BASELINE.md). They send
one request to the private qikly console. Each needs a fresh session.
Installation alone gives neither skill access to a definition or delivery.
Keep the planning session, private tests, diagnostics and usage reports
out of the coding and companion sessions.

## Install from the qikly marketplace

Use the original [gal-a/qikly marketplace](https://github.com/gal-a/qikly).
Skip registration if you already use it. The companion has its own version
and works independently of the general qikly skill.

**Claude Code**

```text
/plugin marketplace add gal-a/qikly
/plugin install qikly-interop@qikly
```

**Codex**

```sh
codex plugin marketplace add gal-a/qikly
codex plugin add qikly-interop@qikly
```

Refresh the marketplace if the companion is missing. Start a new session
after changes. Check that both skill names appear. A single `manifest`
command belongs to an older version. Updating or removing the companion
leaves your original skills and private jobs alone.

**Development status.** These changes are local. A public installation
needs a marketplace revision with both commands and a wheel containing
the private console. The [harness guide](manifest-dev.md) separates tested
installation and offline checks from the unverified model workflow.
