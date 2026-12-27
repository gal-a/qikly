# qikly-interop

Get an independent check on a delivery while your existing agent workflow
continues to decide when the work is complete. Each supported harness has
its own skill. Invoke it explicitly when you want feedback.

## Choose your harness

| Harness | Skill | When to use it |
| --- | --- | --- |
| [manifest-dev](manifest-dev.md) | `manifest` | Prepare private checks from a definition, then review a delivered Python function. |

## Enable the plugin

Choose **qikly-interop** in the [qikly marketplace](https://github.com/gal-a/qikly).
It updates independently of the original `qikly` plugin. If the marketplace
is already registered, skip the first command for your host.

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

If the marketplace lists only the original plugin, refresh the qikly
marketplace in your host and retry. Start a fresh session after installation.
When upgrading, refresh the private operator’s integration files and public
runtime together. The operator checks that the installed skill and shared
rules match its copy.

The plugin supplies instructions. Check your harness guide for the required
skills, private evaluator and isolation before handing work to a coder.
Removing the plugin leaves the original skills and your jobs intact.

## What every integration keeps private

- The private author derives checks from agreed requirements before coding.
  The owner resolves open questions. The coder gets the decisions needed
  to implement the work.
- The skill passes opaque IDs only. Keep private criteria, test source,
  diagnostics and usage reports out of the routing and coding sessions.
  If isolation is unavailable, continue with the original workflow alone.
- Feedback applies to one revision. A missing check gives no evidence.
  Only the owner selects comments to take back to the original workflow.
