"""Run one headless coding agent and print its final pytest draft as JSON."""

import argparse
import json
from pathlib import Path
import subprocess


def final_object(client, stdout):
    reply = json.loads(stdout)
    if client == "qwen":
        if not isinstance(reply, list) or not reply:
            raise ValueError("expected a Qwen JSON event array")
        reply = reply[-1]

    if not isinstance(reply, dict):
        raise ValueError("expected a JSON object")
    if client == "agy":
        if reply.get("status") != "SUCCESS":
            raise ValueError("Antigravity did not report success")
        reply = reply.get("structured_output")
    elif client in ("claude", "qwen"):
        if (
            reply.get("type") != "result"
            or reply.get("subtype") != "success"
            or reply.get("is_error") is not False
        ):
            raise ValueError("expected a successful final result")
        field = "structured_result" if client == "qwen" else "structured_output"
        reply = reply.get(field)

    if (
        not isinstance(reply, dict)
        or reply.keys() != {"source"}
        or not isinstance(reply["source"], str)
    ):
        raise ValueError("expected one structured object with a source string")
    return reply


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("client", choices=("codex", "claude", "agy", "qwen"))
    parser.add_argument("prompt_file", type=Path)
    args = parser.parse_args()
    try:
        schema = Path(__file__).with_name("schema.json").resolve()
        prompt = args.prompt_file.read_text(encoding="utf-8")
        if args.client == "codex":
            command = ["codex", "exec", "--output-schema", str(schema), "-"]
            stdin = prompt
        else:
            schema_text = schema.read_text(encoding="utf-8").strip()
            command = [
                args.client,
                "--output-format",
                "json",
                "--json-schema",
                schema_text,
                "-p",
                prompt,
            ]
            stdin = ""
        completed = subprocess.run(
            command, input=stdin, encoding="utf-8", stdout=subprocess.PIPE, check=True
        )
        draft = final_object(args.client, completed.stdout)
    except subprocess.CalledProcessError as error:
        parser.exit(1, f"{args.client} exited with status {error.returncode}\n")
    except (OSError, ValueError) as error:
        parser.exit(1, f"{args.client}: {error}\n")
    print(json.dumps(draft))


if __name__ == "__main__":
    main()
