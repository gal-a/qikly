"""Observe the installed CLI's first model request. No inference or tool execution."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest

from qikly import manifest_session as session
from qikly.private_checks import available

# The network namespace has only loopback. Record which instructions reached
# the host request, discard the body and refuse to generate a response.
OBSERVER = r"""#!/usr/bin/python3 -IS
import http.server, json, sys, urllib.request
from pathlib import Path

if sys.argv[1] == "list":
    urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=1).close()
    sys.exit(0)

class Observer(http.server.BaseHTTPRequestHandler):
    def reply(self, status, data):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.reply(200, {"version":"0.40.26", "models":[{"name":"fixture:latest"}],
                         "object":"list", "data":[{"id":"fixture:latest","object":"model"}]})

    def do_POST(self):
        data = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/api/show":
            return self.reply(200, {"capabilities":["completion","tools"]})
        if self.path.split("?")[0] in ("/v1/messages", "/v1/responses"):
            body = json.loads(data)
            text = json.dumps(body.get("messages") or body["input"])
            markers = ("/qikly prepare", "/qikly evaluate", "../BASELINE.md",
                       "../references/manifest-dev.md", "manifest-20261227-001234")
            Path("/work/seen").write_text(json.dumps([m for m in markers if m in text]))
        self.reply(400, {"error":{"type":"invalid_request_error","message":"End of test"}})

http.server.HTTPServer(("127.0.0.1", 11434), Observer).serve_forever()
"""


@pytest.mark.skipif(sys.platform != "linux", reason="Requires Linux namespaces")
@pytest.mark.parametrize("host", ["claude", "codex"])
def test_explicit_skill_loading(tmp_path, host):
    if not shutil.which(host):
        pytest.skip(f"{host} CLI unavailable")
    try:
        available()
    except (OSError, subprocess.SubprocessError):
        pytest.skip("Cannot isolate host")
    source = Path(__file__).resolve().parents[1] / "interop/plugin"
    metadata = json.loads((source / f".{host}-plugin/plugin.json").read_bytes())
    plugin = tmp_path / metadata["name"] / metadata["version"]
    shutil.copytree(source, plugin)
    observer = tmp_path / "observer"
    observer.write_text(OBSERVER)
    observer.chmod(0o700)
    empty = tmp_path / "empty"
    empty.mkdir()
    # Exercise the launcher alone. No private console, capability or real runtime.
    setup = SimpleNamespace(
        host=host,
        binary=session.host_binary(host),
        plugin=plugin,
        ollama=observer,
        ollama_lib=empty,
        models=empty,
        model="fixture:latest",
    )
    prefix = "/" if host == "claude" else "$"
    ref = "manifest-20261227-001234"
    refs = {"../BASELINE.md", "../references/manifest-dev.md"}
    for name, prompt, expected in (
        (
            "prepare",
            prefix + "qikly-interop:manifest-prepare " + ref,
            refs | {"/qikly prepare", ref},
        ),
        ("evaluate", prefix + "qikly-interop:manifest-evaluate", refs | {"/qikly evaluate"}),
        ("ordinary", "Describe blue.", set()),
        ("legacy", prefix + "qikly-interop:manifest prepare " + ref, {ref}),
    ):
        work = tmp_path / name
        work.mkdir()
        process = session.Host.launch(setup, work, prompt, plugin)
        try:
            process.wait(timeout=15)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
        assert (work / "seen").is_file(), f"{host} {name} request unobserved"
        assert set(json.loads((work / "seen").read_bytes())) == expected, name
