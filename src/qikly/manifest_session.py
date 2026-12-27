"""Private owner console. Run with python -I -m qikly.manifest_session."""

import argparse
from contextlib import closing
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

from qikly import manifest_adapter as adapter
from qikly.private_checks import authorize, available, digest, encode, read, require, sandbox

REF = r"manifest-[0-9]{8}-[0-9]{6}"
UNAVAILABLE = "Unavailable. Check isolation, installed skills, current agreement and delivery. Ordinary manifest-dev remains available."
CLIENT = r"""#!/usr/bin/python3 -IS
import json, sys, time
from pathlib import Path
Path("/work/request").write_bytes(json.dumps(sys.argv[1:]).encode() + b"\n")
while True:
    reply = Path("/reply").read_bytes()
    if reply.endswith(b"\n"):
        print(reply.decode().strip())
        break
    time.sleep(0.1)
"""
START = """
set -eu
/runtime/bin/ollama serve >/dev/null 2>&1 &
for i in $(seq 1 60); do
    if /runtime/bin/ollama list >/dev/null 2>&1; then exec "$@"; fi
    sleep 1
done
exit 1
"""


def confirm(message):
    return input(message + " Type yes to approve. ") == "yes"


def show(text):
    # Private terminal only. Escape control characters from documents and agents.
    print(json.dumps(text, ensure_ascii=True, indent=2))


def installed(host, name, market, version_pattern, skills):
    if host == "claude":
        home = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))
        require(
            json.loads(read(home / "settings.json"))["enabledPlugins"][f"{name}@{market}"] is True
        )
    else:
        import tomllib

        home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
        require(
            tomllib.loads(read(home / "config.toml").decode())["plugins"][f"{name}@{market}"][
                "enabled"
            ]
            is True
        )
    cache = home / "plugins/cache" / market / name
    if host == "claude":
        entries = json.loads(read(home / "plugins/installed_plugins.json"))["plugins"][
            f"{name}@{market}"
        ]
        (version,) = (row["version"] for row in entries if row["scope"] == "user")
    else:
        (version,) = (
            p.name for p in cache.iterdir() if p.is_dir() and re.fullmatch(version_pattern, p.name)
        )
    require(re.fullmatch(version_pattern, version))
    path = cache / version
    metadata = json.loads(read(path / f".{host}-plugin/plugin.json"))
    require(metadata["name"] == name and metadata["version"] == version)
    for skill in skills:
        require(f"name: {skill}\n" in read(path / "skills" / skill / "SKILL.md").decode())
    return path.resolve(strict=True)


def host_binary(host):
    binary = Path(shutil.which(host)).resolve(strict=True)
    if host == "codex" and binary.suffix == ".js":
        (binary,) = binary.parents[1].glob("node_modules/@openai/codex-linux-*/vendor/*/bin/codex")
    return binary


class Host:
    """Each invocation gets fresh processes, model context, home and working directory."""

    def __init__(self, host, model):
        self.host = host
        require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_./:-]{0,120}", model))
        self.model = model
        self.binary = host_binary(host)
        if host == "codex":
            try:
                check_codex_tools(self.binary)
            except (OSError, ValueError, subprocess.SubprocessError):
                sys.exit(
                    "Codex workspace sandbox unavailable inside Bubblewrap. "
                    "Continue with ordinary manifest-dev."
                )
        self.ollama = Path(shutil.which("ollama")).resolve(strict=True)
        self.ollama_lib = self.ollama.parent.parent / "lib/ollama"
        require(self.ollama_lib.resolve(strict=True) == self.ollama_lib)
        require(os.access(self.ollama_lib / "llama-server", os.X_OK))
        self.models = Path(os.environ.get("OLLAMA_MODELS", Path.home() / ".ollama/models")).resolve(
            strict=True
        )
        require((self.models / "blobs").is_dir() and (self.models / "manifests").is_dir())
        require(not Path.home().resolve().is_relative_to("/usr"))
        for directory in (self.models, self.ollama_lib):
            require(not Path.home().resolve().is_relative_to(directory))
            for name in (".manifest-dev", ".qikly-manifest"):
                private = (Path.home() / name).resolve()
                require(
                    not private.is_relative_to(directory) and not directory.is_relative_to(private)
                )
        self.stock = installed(
            host, "manifest-dev", "manifest-dev", r"16[.]0[.]0", ["do", "define", "figure-out"]
        )
        self.plugin = installed(
            host,
            "qikly-interop",
            "qikly",
            r"0[.]3[.][0-9]+",
            ["manifest-prepare", "manifest-evaluate"],
        )
        for name in ("BASELINE.md", "references/manifest-dev.md"):
            read(self.plugin / "skills" / name)

    def launch(self, work, prompt, plugin=None, mounts=(), output=subprocess.DEVNULL):
        args = sandbox(
            "--ro-bind",
            str(self.binary),
            "/" + self.host,
            "--ro-bind",
            str(self.ollama),
            "/runtime/bin/ollama",
            "--ro-bind",
            str(self.ollama_lib),
            "/runtime/lib/ollama",
            "--setenv",
            "OLLAMA_CONTEXT_LENGTH",
            "32768",
            "--ro-bind",
            str(self.models),
            "/models",
            "--setenv",
            "OLLAMA_MODELS",
            "/models",
            "--setenv",
            "OLLAMA_NO_CLOUD",
            "1",
            "--setenv",
            "HOME",
            "/home/agent",
            "--tmpfs",
            "/home/agent",
            "--bind",
            str(work),
            "/work",
            "--chdir",
            "/work",
            *mounts,
        )
        if self.host == "claude":
            args += [
                "--setenv",
                "ANTHROPIC_BASE_URL",
                "http://127.0.0.1:11434",
                "--setenv",
                "ANTHROPIC_AUTH_TOKEN",
                "local",
                "--setenv",
                "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC",
                "1",
            ]
            command = ["/claude", "-p", prompt, "--model", self.model, "--no-session-persistence"]
            if plugin:
                args += ["--ro-bind", str(plugin), "/plugin"]
                command += ["--plugin-dir", "/plugin"]
        else:
            args += ["--setenv", "CODEX_OSS_BASE_URL", "http://127.0.0.1:11434/v1"]
            command = [
                "/codex",
                "exec",
                "--oss",
                "--local-provider",
                "ollama",
                "--model",
                self.model,
                "--skip-git-repo-check",
                "--no-read-memories",
                "--web-search",
                "disabled",
                "--sandbox",
                "workspace-write",
                prompt,
            ]
            if plugin:
                market = "qikly" if plugin == self.plugin else "manifest-dev"
                name = plugin.parent.name
                cache = f"/home/agent/.codex/plugins/cache/{market}/{name}/{plugin.name}"
                args += ["--ro-bind", str(plugin), cache]
                command += ["-c", f"plugins.{name}@{market}.enabled=true"]
        return subprocess.Popen(
            args + ["/bin/sh", "-c", START, "session", *command],
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.DEVNULL,
        )

    def private(self, prompt, inputs, output, stock=True):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            for name, value in inputs.items():
                (work / name).write_bytes(value.encode())
            finish(self.launch(work, prompt, self.stock if stock else None))
            return read(work / output).decode()

    def stock_prompt(self, skill, argument):
        return ("/" if self.host == "claude" else "$") + "manifest-dev:" + skill + " " + argument


def check_codex_tools(binary):
    # The outer namespace may work while the stock tool sandbox cannot start inside it.
    with tempfile.TemporaryDirectory() as work:
        args = sandbox(
            "--ro-bind",
            str(binary),
            "/codex",
            "--setenv",
            "HOME",
            "/home/agent",
            "--tmpfs",
            "/home/agent",
            "--bind",
            work,
            "/work",
            "--chdir",
            "/work",
        )
        subprocess.run(
            args
            + [
                "/codex",
                "sandbox",
                "-c",
                'sandbox_mode="workspace-write"',
                "--",
                "/usr/bin/touch",
                "/work/request",
            ],
            check=True,
            timeout=20,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        require(Path(work, "request").is_file())


def finish(process):
    try:
        require(process.wait(timeout=3600) == 0)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()


def dispatch(raw, grant, operation):
    require(len(raw) < 256)
    request = json.loads(raw)
    if request == ["evaluate"]:
        request.append(grant[1])
    require(isinstance(request, list) and len(request) == 2)
    authorize(grant, *request)
    return operation(*request)


def invoke(host, prompt, grant, operation):
    # Stock tool sandboxes can deny even local socket connections. Bind two fixed
    # files per session so the owner never resolves a path chosen by the agent.
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        client = root / "client"
        client.write_text(CLIENT, encoding="utf-8")
        client.chmod(0o500)
        work = root / "empty"
        work.mkdir()
        request = root / "request"
        response = root / "reply"
        request.touch()
        response.touch()
        process = host.launch(
            work,
            prompt,
            host.plugin,
            (
                "--ro-bind",
                str(client),
                "/qikly",
                "--bind",
                str(request),
                "/work/request",
                "--ro-bind",
                str(response),
                "/reply",
            ),
        )
        try:
            deadline = time.monotonic() + 3600
            with request.open("rb", buffering=0) as channel:
                while process.poll() is None and time.monotonic() < deadline:
                    channel.seek(0)
                    raw = channel.read(256)
                    require(len(raw) < 256)
                    if raw.endswith(b"\n"):
                        reply = dispatch(raw, grant, operation)
                        response.write_bytes(encode(reply) + b"\n")
                        finish(process)
                        return reply
                    time.sleep(0.1)
            raise RuntimeError
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()


def choose(items, message):
    if not items:
        raise ValueError(message)
    if len(items) == 1:
        return items[0]
    show(items)
    selected = input("Select one ID. ")
    require(selected in items)
    return selected


def approve(source, public, proposal):
    show({"original": source, "execution": public, "private review": proposal})
    return confirm(
        "Are all decisions, methods and required examples preserved, every private probe withheld, all cases justified and this exact execution copy approved for release and any needed private /define edit?"
    )


def amend(host, source, instruction, extra=None):
    prompt = host.stock_prompt("define", "/work/agreement.md --autonomous " + instruction)
    return host.private(prompt, {"agreement.md": source, **(extra or {})}, "agreement.md")


def run(host, store, root, request):
    prefix = "/" if host.host == "claude" else "$"
    command = re.fullmatch(
        re.escape(prefix)
        + rf"(qikly-interop:manifest-prepare|qikly-interop:manifest-evaluate|manifest-dev:do)(?: ({REF}))?",
        request,
    )
    if not command:
        return "Use one installed command with a valid reference."
    name, ref = command.groups()
    action = name.rsplit("-", 1)[-1] if name.startswith("qikly") else "do"
    if action == "prepare":
        if not ref or ref in store.jobs():
            return "Supply one new private manifest reference."
    elif not store.jobs() or (ref and ref not in store.jobs()):
        return "No job. Prepare the definition before coding."
    elif not ref:
        ref = choose(store.jobs(), "Choose a prepared job.")
    require(ref and re.fullmatch(REF, ref))
    definition = Path.home() / ".manifest-dev/manifests" / (ref + ".md")
    if action == "prepare" and (definition.is_symlink() or not definition.is_file()):
        return "Supply a valid private definition reference."
    grant = (action, ref)
    if action != "prepare":
        job = store.get(ref)
        adapter.current(job, definition)
    if action == "do":
        require(confirm("Assign stock /do on the approved copy in a fresh workspace?"))
        adapter.current(job, definition)
        work = Path(tempfile.mkdtemp(prefix=ref + "-", dir=root))
        with tempfile.TemporaryDirectory() as tmp:
            execution = Path(tmp) / "execution.md"
            execution.write_bytes(job["execution"].encode())
            with tempfile.TemporaryFile() as output:
                process = host.launch(
                    work,
                    host.stock_prompt("do", "/work/execution.md"),
                    host.stock,
                    ("--ro-bind", str(execution), "/work/execution.md"),
                    output,
                )
                finish(process)
                output.seek(0)
                report = output.read(262145)
                require(0 < len(report) <= 262144)
                show(report.decode())
                require(
                    confirm(
                        "Does the stock report identify this delivery and its verification outcome?"
                    )
                )
        read(work / "candidate.py")
        store.put("delivery:" + work.name, dict(job=digest(encode(job))))
        return f"Workspace {work.name}. Check stock /do verification separately. Process exit does not establish completion."

    if action == "prepare":

        def prepare(op, reference):
            if op != "prepare":
                raise PermissionError
            job, question = adapter.prepare(
                grant,
                reference,
                definition,
                lambda source: host.private(
                    adapter.AUTHOR, {"agreement.md": source}, "proposal.json", False
                ),
                approve,
                lambda source, public: amend(
                    host,
                    source,
                    "Apply only the owner-approved substitutions in approved.md. Preserve all unrelated text.",
                    {"approved.md": public},
                ),
            )
            if question:
                show(question)
                if confirm("Is this question public and approved for isolated figure-out?"):
                    show(
                        host.private(
                            host.stock_prompt(
                                "figure-out",
                                "--no-docs --no-log Read question.txt and write the open decision to decision.txt. Do not decide it.",
                            ),
                            {"question.txt": question},
                            "decision.txt",
                        )
                    )
                return "Owner decision needed. Amend privately with /define and prepare the revised definition."
            store.put(reference, job)
            return "Prepared. Assign stock /do separately."

        return invoke(host, request, grant, prepare)

    choices = [
        p.name
        for p in root.glob(ref + "-*")
        if not p.is_symlink() and store.has("delivery:" + p.name)
    ]
    if not choices:
        return "No delivery. Assign stock /do separately."
    chosen = choose(choices, "Choose a delivery.")
    require(store.get("delivery:" + chosen)["job"] == digest(encode(job)))
    delivery = root / chosen / "candidate.py"
    revision = digest(read(delivery))
    show({"workspace": chosen, "revision": revision})
    require(confirm("Check this exact delivered candidate.py without repair?"))

    def evaluate(op, reference):
        if op != "evaluate":
            raise PermissionError
        require(digest(read(delivery)) == revision)
        report = adapter.evaluate(grant, reference, job, definition, delivery)
        require(report["revision"] == revision)
        store.put("result:" + report["run"], report)
        return dict(run=report["run"], revision=revision, obligations=adapter.findings(job, report))

    reply = invoke(host, request, grant, evaluate)
    show(reply)
    for key in reply["obligations"]:
        show({key: job["mapping"][key]["claim"]})
    report = store.get("result:" + reply["run"])
    if any(item["differences"] for item in reply["obligations"].values()):
        keys = input(
            "Select only differing IDs for private /define, separated by spaces. Blank keeps all out. "
        ).split()
        if keys:
            evidence = adapter.selection(job, report, keys, definition, delivery)
            show(evidence)
            if confirm("Send only this advice to private /define on the reviewed copy?"):
                require(adapter.selection(job, report, keys, definition, delivery) == evidence)
                amended = amend(
                    host,
                    job["execution"],
                    "Consider only selected.txt as advice. Keep correct requirements and all limits.",
                    {"selected.txt": evidence},
                )
                require(adapter.selection(job, report, keys, definition, delivery) == evidence)
                adapter.gates(amended)
                show(amended)
                if amended != job["execution"] and confirm(
                    "Save as a new private definition for fresh preparation?"
                ):
                    require(adapter.selection(job, report, keys, definition, delivery) == evidence)
                    target = definition.with_name(
                        datetime.now().strftime("manifest-%Y%m%d-%H%M%S.md")
                    )
                    with target.open("xb") as file:
                        file.write(amended.encode())
                    print("Prepare", target.stem, "before another assignment.")
    return (
        "Advisory only. Check the implementation, specification and tests. Stock completion stands."
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", choices=["claude", "codex"])
    parser.add_argument("model", help="installed local Ollama model")
    args = parser.parse_args()
    os.umask(0o077)
    require(sys.stdin.isatty() and sys.stdout.isatty() and sys.flags.isolated)
    available()
    host = Host(args.host, args.model)
    root = Path.home() / ".qikly-manifest"
    root.mkdir(mode=0o700, exist_ok=True)
    require(
        not root.is_symlink()
        and root.stat().st_uid == os.getuid()
        and not root.stat().st_mode & 0o077
    )
    require(not root.resolve().is_relative_to("/usr"))
    request = input("Enter one explicit companion or stock /do command. ")
    show({"provider": "offline Ollama", "model": args.model, "command": request})
    require(
        confirm(
            "Approve this operation and its local sessions on the selected inputs, zero provider cost, no automatic retries?"
        )
    )
    with closing(adapter.Store(root / "jobs.sqlite")) as store:
        show(run(host, store, root, request))


if __name__ == "__main__":
    try:
        main()
    except (Exception, KeyboardInterrupt):
        sys.exit(UNAVAILABLE)
