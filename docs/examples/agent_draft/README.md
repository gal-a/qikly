# Deliver a pytest draft from a headless coding agent

Use [one JSON Schema](schema.json) to receive a pytest draft from any of four
clients. Its only field, `source`, holds the complete Python module, including
the imports. The caller supplies the prompt, expected case IDs and destination.
The example uses Python 3.10+ and one installed, configured agent CLI.

## Request a draft

In a disposable checkout of the project under test, put the behavior, examples
and test IDs you want in a prompt file. For
[the pricing example](../pricing/), you could use this prompt.

```text
Write a pytest module for pricing.apply_discount(price, discount_rate).
In test_control, assert that apply_discount(100, 25) returns 75.0.
In test_trigger, assert that apply_discount(100, 100) raises ValueError.
Return one JSON object whose source string is the complete Python module.
Leave files alone and return the draft in your final answer.
```

Choose one client. Replace the script and prompt paths with your own.
The script looks up the client on `PATH`, including npm’s `.cmd` launchers on
Windows. It sends the prompt over stdin so large inputs stay off the command line.
This prints the final object as JSON to stdout and leaves client diagnostics on
stderr. Capture stdout in a fresh location and advance only if the command
succeeds.

```bash
python3 /path/to/agent_draft/deliver_draft.py codex prompt.txt
python3 /path/to/agent_draft/deliver_draft.py claude prompt.txt
python3 /path/to/agent_draft/deliver_draft.py agy prompt.txt
python3 /path/to/agent_draft/deliver_draft.py qwen prompt.txt
```

| Client | Schema option | Final object after a successful exit |
| --- | --- | --- |
| [Codex](https://developers.openai.com/codex/noninteractive/) | `exec --output-schema` with the file path | The JSON on stdout in the default output mode |
| [Claude Code](https://code.claude.com/docs/en/headless#get-structured-output) | `-p --output-format json --json-schema` with the schema text | `structured_output` in the successful result |
| [Antigravity](https://antigravity.google/docs/cli/headless/#structured-output-with-a-schema) (`agy`) | [Stream one prompt](https://antigravity.google/docs/cli/headless/#stream-prompts-from-stdin) with `--json-schema` and the file path | `result.structured_output` in the final successful event |
| [Qwen Code](https://qwenlm.github.io/qwen-code-docs/en/users/features/structured-output/#output-shape-per-format) | `--output-format json --json-schema` with the schema text and [stdin](https://qwenlm.github.io/qwen-code-docs/en/users/features/headless/#stdin-input) | `structured_result` in the last event, a successful `result` |

By default, `claude -p` can run project hooks and connect to MCP servers.
To skip discovery of these and `CLAUDE.md`, add [`--bare`](https://code.claude.com/docs/en/headless#start-faster-with-bare-mode)
to the Claude command in the script. Settings and permissions still apply.
Bare mode needs API or provider credentials and skips subscription login.

The script stops on a failed client or a missing or malformed final result.
Free-text fields such as `response` and `result` can include competing JSON
objects. Read the designated structured field.

## Check the draft before use

The output is a candidate. The schema checks its shape and the client controls
its own tool permissions. Keep the prompt and model output in separate files
from your working tests. Save `source` to a caller-chosen staging file such
as `drafts/test_pricing.py.txt` and run Qikly's local draft check.

```bash
qikly --check-draft drafts/test_pricing.py.txt
```

Review the Python before collection. Pytest imports test modules during
collection. After review, run collection in isolation and compare the collected
IDs with those you requested. Run the tests in isolation on the relevant
revisions to confirm which cases pass and which fail for the expected reason.
Use a draft to replace working tests only after those checks pass.

The example uses the ordinary CLI output contracts. Set the client permissions,
execution isolation and job timeout in your runner.
