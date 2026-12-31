"""Run the example against local stand-ins without contacting a model."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

EXAMPLE = Path(__file__).resolve().parents[1] / "docs/examples/agent_draft"
DRAFT = {"source": "def test_control():\n    assert 2 + 2 == 4\n"}
SUCCESS = {"type": "result", "subtype": "success", "is_error": False}


@pytest.mark.parametrize("client", ["codex", "claude", "agy", "qwen"])
def test_delivery(tmp_path, client):
    folder = tmp_path / "agent bin"
    folder.mkdir()
    stub = folder / "stub.py"
    stub.write_text("""
import json
from pathlib import Path
import sys

Path("args.json").write_text(json.dumps(sys.argv[1:]))
Path("stdin").write_bytes(sys.stdin.buffer.read())
sys.stdout.buffer.write(Path("reply").read_bytes())
sys.exit(int(Path("status").read_text()))
""")
    if os.name == "nt":
        (folder / f"{client}.cmd").write_text(f'@"{sys.executable}" "{stub}" %*\n')
    else:
        launcher = folder / client
        launcher.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{stub}" "$@"\n')
        launcher.chmod(0o700)

    prompt = "line one\n" + '€ " & | %PATH% ' * 12000
    (tmp_path / "prompt.txt").write_bytes(prompt.encode())

    def run(reply, status=0):
        (tmp_path / "reply").write_bytes(reply.encode())
        (tmp_path / "status").write_text(str(status))
        return subprocess.run(
            [sys.executable, str(EXAMPLE / "deliver_draft.py"), client, "prompt.txt"],
            cwd=tmp_path,
            env=dict(os.environ, PATH=str(folder)),
            capture_output=True,
            timeout=15,
        )

    result = {"status": "SUCCESS", "structured_output": DRAFT, "response": '{"source":"wrong"}'}
    reply = {
        "codex": json.dumps(DRAFT),
        "claude": json.dumps(dict(SUCCESS, structured_output=DRAFT)),
        "agy": '{"event":"init"}\n' + json.dumps({"event": "result", "result": result}) + "\n",
        "qwen": json.dumps([{}, dict(SUCCESS, structured_result=DRAFT)]),
    }[client]
    done = run(reply)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == DRAFT
    args = json.loads((tmp_path / "args.json").read_text())
    stdin = (tmp_path / "stdin").read_bytes().decode()
    schema = EXAMPLE / "schema.json"
    if client == "codex":
        assert args == ["exec", "--output-schema", str(schema), "-"]
    elif client == "agy":
        assert args == [
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--json-schema",
            str(schema),
        ]
        assert json.loads(stdin) == {"event": "user", "message": {"content": prompt}}
    else:
        prefix = ["-p"] if client == "claude" else []
        assert args[:-1] == [*prefix, "--output-format", "json", "--json-schema"]
        assert json.loads(args[-1]) == json.loads(schema.read_text())
    if client != "agy":
        assert stdin == prompt

    rejected_runs = [run(reply, 55), run("{}")]
    if client == "agy":
        for invalid in (
            dict(result, status="ERROR"),
            {"status": "SUCCESS", "response": result["response"]},
        ):
            rejected_runs.append(run(json.dumps({"event": "result", "result": invalid})))
    for rejected in rejected_runs:
        assert rejected.returncode == 1
        assert rejected.stdout == b""
