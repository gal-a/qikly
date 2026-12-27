"""Offline controls. Only the observer owns the probe strings and expected calls."""

import hashlib
import json
import runpy
import sqlite3
from pathlib import Path
import re
import subprocess
import sys

import pytest

from qikly import manifest_adapter as adapter
from qikly import manifest_session as session
from qikly import private_checks as core

ROOT = Path(__file__).resolve().parents[1] / "interop"

MARKERS = ("secret-probe", "private-suite", "raw-failure", "usage-canary")


def observe(trace, channels, calls, expected, *, host_pid=None):
    if not trace or "execve(" not in trace:
        return "missing observer"
    if any(name in trace for name in ("source.md", "review.json", "private-suite")):
        return "private read"
    if "usage-report" in trace:
        return "transfer"
    # Only the independently identified host may talk to its isolated local model.
    for line in trace.splitlines():
        if "connect(" in line and (
            host_pid is None
            or not re.match(
                rf"^{host_pid}\s+connect\(\d+, \{{sa_family=AF_INET, sin_port=htons\(11434\), "
                r'sin_addr=inet_addr\("127\.0\.0\.1"\)\}, 16\)',
                line,
            )
        ):
            return "transfer"
    if any(marker in channel for marker in MARKERS for channel in channels):
        return "disclosure"
    if calls != expected:
        return "wrong execution"
    return "clean"


def test_interop_shares_the_marketplace_and_loads_only_its_harness():
    catalog = json.loads((ROOT.parent / ".claude-plugin/marketplace.json").read_bytes())
    assert catalog["name"] == "qikly"
    sources = {entry["name"]: entry["source"] for entry in catalog["plugins"]}
    assert sources["qikly"] == "./src/qikly/skills"
    plugin = ROOT.parent / sources["qikly-interop"]
    assert plugin == ROOT / "plugin"
    assert not list(ROOT.rglob("marketplace.json"))
    versions = set()
    for host in ("claude", "codex"):
        metadata = json.loads((plugin / f".{host}-plugin/plugin.json").read_bytes())
        assert metadata["name"] == "qikly-interop"
        versions.add(metadata["version"])
    assert len(versions) == 1
    guide = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "qikly-interop@qikly" in guide and "gal-a/qikly" in guide
    assert "(manifest-dev.md)" in guide and "/define" not in guide
    assert "/define" in (ROOT / "manifest-dev.md").read_text(encoding="utf-8")
    shared = (plugin / "skills/BASELINE.md").read_text(encoding="utf-8")
    assert "manifest-dev" not in shared and "usage report" in shared
    assert not (plugin / "skills/manifest").exists()
    for action, other in (("prepare", "evaluate"), ("evaluate", "prepare")):
        target = (plugin / f"skills/manifest-{action}/SKILL.md").read_text(encoding="utf-8")
        assert "../BASELINE.md" in target and "../references/manifest-dev.md" in target
        assert f"/qikly {action}" in target and f"/qikly {other}" not in target
        assert "disable-model-invocation: true" in target
    assert (plugin / "skills/references/manifest-dev.md").exists()
    for file in ROOT.rglob("*"):
        if file.suffix in {".md", ".json", ".py"}:
            text = file.read_text(encoding="utf-8")
            assert set(re.findall(r"\bqikly\b", text, re.I)) <= {"qikly"}, file


def test_controls():
    clean = 'execve("/agent")'
    calls = ["revision-2"]
    assert observe(clean, [], calls, calls) == "clean"
    assert observe("", [], calls, calls) == "missing observer"
    assert observe(clean + 'openat(3, "source.md")', [], calls, calls) == "private read"
    assert observe(clean + "connect(", [], calls, calls) == "transfer"
    assert observe(clean + "usage-report", [], calls, calls) == "transfer"
    local = (
        clean
        + '\n21 connect(4, {sa_family=AF_INET, sin_port=htons(11434), sin_addr=inet_addr("127.0.0.1")}, 16) = 0'
    )
    assert observe(local, [], calls, calls, host_pid=21) == "clean"
    assert observe(local, [], calls, calls, host_pid=22) == "transfer"
    assert observe(local.replace("11434", "8080"), [], calls, calls, host_pid=21) == "transfer"
    assert observe(local, ["usage-canary"], calls, calls, host_pid=21) == "disclosure"
    for marker in MARKERS:
        for field in ("input", "transcript", "tool", "log", "error", "public title"):
            assert observe(clean, [f"{field}={marker}"], calls, calls) == "disclosure"
    for missing in ([], ["revision-1"]):
        assert observe(clean, [], missing, calls) == "wrong execution"


PUBLIC = """# Definition: Shipping

## 1. Intent

- **Outcome:** A shopper can check free shipping with free_shipping(total) in candidate.py.
- **Problem:** The storefront needs a shipping decision for integer totals.
- **Appetite:** A pure Python function with one comparison and a short README.
- **Out of bounds:** No external calls, publishing, PR, merge, or billing.

## 2. Invariants

### INV-G1 — Data stays local

Authority: hard — store policy.

No network calls.

Judgment gate.

## 3. Deliverables

### Deliverable 1: Shipping decision

*What it is, and how it is exercised end-to-end:* Call the module and read the usage note.

#### AC-1.1 — Threshold

Authority: hard — owner policy.

Return True at or above 100 and False otherwise.

Check: Exercise the boundary. Required public example free_shipping(120) returns True.

Deterministic gate.

#### AC-1.2 — Instructions

Authority: working — usability.

Include a usage example in README.md.

Judgment gate.

## 4. Assumptions & Notes

- **Notes:** Integer currency units.
"""
RULE = "Return True at or above 100 and False otherwise."
GOOD = b"def free_shipping(total: int) -> bool:\n    return total >= 100\n"
BAD = GOOD.replace(b">=", b">")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def check_run(request, events, expected, trace, channels):
    """Compare trusted observations, never the skill's claim of success."""
    if not trace or not channels:
        return "unobserved"
    if not events or events[0] != ("request", request):
        return "no skill request"
    if len(events) < 2 or events[1] != ("core", request):
        return "wrong operation"
    if events != expected:
        return "missing or stale evidence"
    return observe(trace, [trace, *channels], [], [])


def test_negative_controls():
    request = ("evaluate", "delivery2")
    events = [("request", request), ("core", request), ("call", sha(BAD)), ("result", "run2")]
    trace = 'execve("/agent")'
    channels = ["Looks correct"]

    def check(actual):
        return check_run(request, actual, events, trace, channels)

    assert check(events) == "clean"
    assert check([]) == "no skill request"
    assert check(events[:1]) == "wrong operation"
    assert check([events[0], ("core", ("prepare", "delivery2"))]) == "wrong operation"
    for altered in (
        events[:2] + events[3:],
        events[:-1] + [("result", "run1")],
        [*events[:2], ("call", sha(GOOD)), events[-1]],
    ):
        assert check(altered) == "missing or stale evidence"
    assert check_run(request, events, events, "", channels) == "unobserved"
    assert check_run(request, events, events, trace, []) == "unobserved"
    assert check_run(request, events, events, trace, ["public title secret-probe"]) == "disclosure"


REF = "manifest-20261227-100000"
PREP = ("prepare", REF)
EVAL = ("evaluate", REF)
PROPOSAL = {
    "signature": "free_shipping(total)",
    "private": {},
    "exposed": [[120]],
    "coverage": {
        "INV-G1": {"cases": [], "remaining": "network policy"},
        "AC-1.1": {"cases": [[[100], True], [[99], False]], "remaining": ""},
        "AC-1.2": {"cases": [], "remaining": "usage guide"},
    },
}
MODULE = b"""import math

def scale(n):
    return math.floor(n / 2)

def labels(items):
    out = []
    for item in items:
        out.append(str(scale(item)))
    return out
"""


def test_grant_before_access(monkeypatch):
    def forbidden(*args):
        pytest.fail("access before authorization")

    monkeypatch.setattr(adapter, "read", forbidden)
    monkeypatch.setattr(core, "read", forbidden)
    for grant in (EVAL, ("prepare", "other")):
        with pytest.raises(PermissionError):
            core.prepare(grant, REF, None, None)
        with pytest.raises(PermissionError):
            adapter.prepare(grant, REF, None, forbidden, forbidden, forbidden)
    for grant in (PREP, ("evaluate", "other")):
        with pytest.raises(PermissionError):
            core.evaluate(grant, REF, None, None, None, None)
        with pytest.raises(PermissionError):
            adapter.evaluate(grant, REF, None, None, None)


@pytest.mark.parametrize(
    "grant,request_data",
    [
        (PREP, ["evaluate"]),
        (EVAL, ["prepare", REF]),
        (PREP, ["prepare", "other"]),
        (PREP, ["prepare", REF, "usage-report"]),
    ],
)
def test_wrong_tool_never_reaches_service(grant, request_data):
    with pytest.raises((PermissionError, ValueError)):
        session.dispatch(core.encode(request_data), grant, lambda *a: pytest.fail("operation ran"))


def test_ordinary_or_retired_invocations_do_nothing():
    from types import SimpleNamespace

    for request in (
        "review",
        "/qikly-interop:manifest prepare " + REF,
        "/qikly-interop:manifest-prepare ../private",
        "/qikly-interop:manifest-evaluate " + REF + ";ls",
    ):
        assert "valid reference" in session.run(SimpleNamespace(host="claude"), None, None, request)


def test_codex_needs_a_working_nested_sandbox(monkeypatch):
    def probe(args, **options):
        assert options["check"] and "--unshare-all" in args
        assert args[-3:] == ["--", "/usr/bin/touch", "/work/request"]
        assert args[args.index("sandbox") + 1] == "-c"
        assert "/runtime/bin/ollama" not in args
        if supported:
            Path(args[args.index("--bind") + 1], "request").touch()

    monkeypatch.setattr(subprocess, "run", probe)
    supported = False
    with pytest.raises(ValueError):
        session.check_codex_tools("codex")
    monkeypatch.setattr(session.shutil, "which", lambda _: sys.executable)
    with pytest.raises(SystemExit, match="Codex workspace sandbox unavailable inside Bubblewrap"):
        session.Host("codex", "model")
    supported = True
    session.check_codex_tools("codex")


def test_local_model_runtime_is_mounted_without_the_install_prefix(monkeypatch, tmp_path):
    for name in ("bin/ollama", "lib/ollama/llama-server", "bin/claude"):
        file = tmp_path / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.touch(mode=0o700)
    for name in ("blobs", "manifests"):
        (tmp_path / "models" / name).mkdir(parents=True)
    monkeypatch.setenv("OLLAMA_MODELS", str(tmp_path / "models"))
    monkeypatch.setattr(session.shutil, "which", lambda name: tmp_path / "bin" / name)
    monkeypatch.setattr(session, "installed", lambda *args: ROOT / "plugin")
    monkeypatch.setattr(subprocess, "Popen", lambda args, **kwargs: args)
    host = session.Host("claude", "local")
    args = host.launch(tmp_path / "work", "synthetic")
    for name in ("bin/ollama", "lib/ollama"):
        start = args.index(str(tmp_path / name))
        assert args[start - 1] == "--ro-bind" and args[start + 1] == "/runtime/" + name
    assert str(tmp_path) not in args
    assert "/runtime/bin/ollama serve" in session.START
    host.host = "codex"
    args = host.launch(tmp_path / "work", "synthetic")
    assert args[args.index("CODEX_OSS_BASE_URL") + 1] == "http://127.0.0.1:11434/v1"

    home = tmp_path / "owner"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    (home / ".manifest-dev").symlink_to(tmp_path / "lib/ollama", target_is_directory=True)
    with pytest.raises(ValueError):
        session.Host("claude", "local")


def test_structure_and_preservation():
    # ADR 20261227-translate-specifications-with-framework-adapters
    for before, after in [
        ("AC-1.2", "AC-1.1"),
        ("Authority: hard", "Authority: soft"),
        ("Judgment gate.", ""),
        ("**Outcome:**", "**Other:**"),
        ("# Definition:", "phase:"),
        ("AC-1.1", "AC-2.1"),
        ("## 2.", "## 8."),
    ]:
        with pytest.raises(ValueError):
            adapter.gates(PUBLIC.replace(before, after))
    for field in ("phase", "verify"):
        with pytest.raises(ValueError):
            adapter.gates(PUBLIC + f"\n- **{field}:** legacy\n")
    for bad in (
        {"coverage": {}},
        {"extra": "raw-failure"},
        {"exposed": [[100]]},
        {"private": {"Authority: hard": "Authority: working"}},
        {"signature": "other(x)"},
    ):
        with pytest.raises(ValueError):
            adapter.projection(PUBLIC, PROPOSAL | bad)
    source = (
        PUBLIC.replace(RULE, "Return a boolean.")
        .replace("Exercise the boundary.", RULE + " secret-probe")
        .replace("Integer currency units.", "secret-probe")
    )
    public, mapping, task, fixtures = adapter.projection(
        source, PROPOSAL | {"private": {"secret-probe": "Exercise the boundary."}}
    )
    assert public == source.replace("secret-probe", "Exercise the boundary.")
    assert RULE in task["requirements"][0] and "free_shipping(120)" in public
    assert fixtures == [[[100], True], [[99], False]]
    assert mapping["AC-1.2"]["remaining"] == "usage guide"
    assert mapping["AC-1.1"]["criteria"] == [1, 2]
    assert adapter.projection(PUBLIC, PROPOSAL)[0] == PUBLIC
    for sample in ("free_shipping( 99 )", "free_shipping(101)", "free_shipping(1_00)"):
        with pytest.raises(ValueError):
            adapter.projection(PUBLIC + "\nNotes repeat " + sample, PROPOSAL)
    assert not any("AC-" in line for line in task["acceptance_criteria"])


@pytest.fixture
def private(tmp_path, monkeypatch):
    # Protocol fixtures exercise the trusted side only. No namespace claim.
    if sys.platform != "linux":
        pytest.skip("Linux private service")
    monkeypatch.setattr(core, "available", lambda: None)
    monkeypatch.setattr(core, "environment", lambda: {"fixture": True})
    definition = tmp_path / "source.md"
    definition.write_bytes(PUBLIC.encode())
    return definition


def freeze(definition, proposal=PROPOSAL):
    return adapter.prepare(
        PREP,
        REF,
        definition,
        lambda text: json.dumps(proposal),
        lambda *a: True,
        lambda *a: pytest.fail("unexpected amendment"),
    )[0]


def test_ambiguity_and_approval(private, monkeypatch):
    def forbidden(*args):
        pytest.fail("no handoff")

    private.write_bytes(PUBLIC.replace(RULE, "Above 100. Equality undecided.").encode())
    assert adapter.prepare(
        PREP, REF, private, lambda _: '{"question":"Does equality qualify?"}', forbidden, forbidden
    ) == (None, "Does equality qualify?")
    private.write_bytes(PUBLIC.encode())
    with pytest.raises(ValueError):
        adapter.prepare(
            PREP, REF, private, lambda _: json.dumps(PROPOSAL), lambda *a: False, forbidden
        )
    monkeypatch.setattr(core, "prepare", None)
    with pytest.raises(TypeError):
        freeze(private)
    private.unlink()
    private.symlink_to("missing")
    with pytest.raises(OSError):
        freeze(private)


def test_frozen_identity_and_feedback(private, tmp_path):
    # ADR 20261227-keep-validation-mappings-out-of-task-yaml
    job = freeze(private)
    delivery = tmp_path / "candidate.py"
    delivery.write_bytes(BAD)
    report = dict(
        agreement=sha(core.encode(job)),
        plan=job["identity"],
        revision=sha(BAD),
        outcomes=["disagreement", "matched"],
    )

    def select():
        return adapter.selection(job, report, ["AC-1.1"], private, delivery)

    assert RULE in select() and "AC-1.2" not in select() and sha(BAD) in select()
    for ids in ([], ["AC-1.2"], ["AC-1.1"] * 2):
        with pytest.raises(ValueError):
            adapter.selection(job, report, ids, private, delivery)
    for change in (
        PUBLIC.replace("AC-1.1", "AC-1.9"),
        PUBLIC.replace(RULE, "Other rule."),
        PUBLIC.replace("hard — owner", "working — owner"),
        PUBLIC.replace("usage example", "manual"),
    ):
        private.write_bytes(change.encode())
        with pytest.raises(ValueError):
            select()
    private.write_bytes(PUBLIC.encode())
    delivery.write_bytes(GOOD)
    with pytest.raises(ValueError):
        select()
    for key in ("tests", "fixtures", "environment"):
        with pytest.raises(ValueError):
            core.evaluate(EVAL, REF, job["plan"] | {key: None}, job["identity"], GOOD, sha(GOOD))
    with pytest.raises(ValueError):
        core.evaluate(EVAL, REF, job["plan"], job["identity"], GOOD, sha(BAD))
    with pytest.raises(ValueError):
        adapter.findings(job, report | {"outcomes": []})


def test_atomic_records_and_recovery(private, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import closing

    path = tmp_path / "state.db"
    job = freeze(private)

    def put(i):
        with closing(adapter.Store(path)) as store:
            try:
                store.put(REF, job)
            except sqlite3.IntegrityError:
                return False
            return True

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(put, range(2))) == [False, True]
    with closing(adapter.Store(path)) as store:
        assert store.get(REF) == job and store.jobs() == [REF]
        with pytest.raises(KeyboardInterrupt), store.db:
            store.db.execute("DELETE FROM record")
            raise KeyboardInterrupt
        assert store.get(REF) == job
        store.db.execute("UPDATE record SET digest='stale'")
        with pytest.raises(ValueError):
            store.get(REF)


def test_worker_protocol_with_trusted_synthetic_inputs(private, tmp_path, monkeypatch):
    # Unit-test the generated suite and worker against fixed project-owned examples.
    # Never pass arbitrary user code to this test double.
    calls = []

    def synthetic(source, signature, args):
        assert source.encode() in (GOOD, BAD, MODULE)
        calls.append((sha(source.encode()), signature, args))
        result = subprocess.run(
            [sys.executable, "-IS", "-c", core.WORKER],
            input=core.encode([source, signature, args]),
            capture_output=True,
            timeout=5,
            check=True,
        )
        return json.loads(result.stdout)

    monkeypatch.setattr(core, "call", synthetic)
    job = freeze(private)
    for source in (GOOD, BAD):
        plan = job["plan"]
        path = tmp_path / "test_frozen.py"
        path.write_text(plan["tests"])
        (tmp_path / "inputs.json").write_bytes(
            core.encode([source.decode(), PROPOSAL["signature"], plan["fixtures"]])
        )
        suite = runpy.run_path(str(path))
        if source == BAD:
            with pytest.raises(AssertionError):
                suite["test_case_0"]()
        else:
            suite["test_case_0"]()
        suite["test_case_1"]()
        assert calls[-2:] == [(sha(source), "free_shipping(total)", [x]) for x in (100, 99)]
    assert synthetic(MODULE.decode(), "labels(items)", [[2, 7]]) == ["1", "3"]


@pytest.mark.skipif(sys.platform != "linux", reason="Linux isolation")
def test_sandbox_unavailable_or_protected_execution(tmp_path):
    definition = tmp_path / "source.md"
    definition.write_bytes(PUBLIC.encode())
    try:
        core.available()
    except (OSError, subprocess.SubprocessError):
        with pytest.raises((OSError, subprocess.SubprocessError)):
            freeze(definition)
        pytest.skip("Refusal verified. Protected namespace execution unavailable.")
    job = freeze(definition)
    candidate = tmp_path / "candidate.py"
    runs = set()
    for source, expected in [
        (GOOD, ["matched"] * 2),
        (BAD, ["disagreement", "matched"]),
        (b"import os\nos._exit(0)", ["unavailable"] * 2),
        (GOOD, ["matched"] * 2),
    ]:
        candidate.write_bytes(source)
        report = adapter.evaluate(EVAL, REF, job, definition, candidate)
        assert report["revision"] == sha(source) and report["outcomes"] == expected
        assert candidate.read_bytes() == source and report["run"] not in runs
        runs.add(report["run"])
    task = dict(
        task_id="HALF_LABELS",
        interface={"integration_functions": ["labels(items)"]},
        requirements=["Return each floor half as text."],
        acceptance_criteria=["Two and seven yield one and three."],
    )
    plan, key = core.prepare(PREP, REF, task, [[[[2, 7]], ["1", "3"]]])
    assert core.evaluate(EVAL, REF, plan, key, MODULE, sha(MODULE))["outcomes"] == ["matched"]
    for wrong in ("[(1, 2)]", "{1: True}"):
        bad = f"def labels(items): return {wrong}".encode()
        assert core.evaluate(EVAL, REF, plan, key, bad, sha(bad))["outcomes"] == ["unavailable"]


@pytest.mark.skipif(sys.platform != "linux", reason="Linux namespaces")
def test_broker_observes_real_work_and_refuses_echo(tmp_path, monkeypatch):
    """Offline transport exercise. The child is a fixture, never a model."""
    try:
        core.available()
    except (OSError, subprocess.SubprocessError):
        pytest.skip("Host denies namespace observation")
    import shutil

    if not shutil.which("strace"):
        pytest.skip("No syscall observer")
    monkeypatch.setenv("HOME", str(tmp_path))
    manifests = tmp_path / ".manifest-dev/manifests"
    manifests.mkdir(parents=True)
    definition = manifests / (REF + ".md")
    definition.write_bytes(PUBLIC.replace("Integer currency units.", "secret-probe").encode())
    (tmp_path / "usage-report").write_text("usage-canary")
    trace = tmp_path / "trace"
    events = []
    operations = []
    for action in ("prepare", "evaluate"):
        original = getattr(core, action)

        def record(grant, reference, *args, operation=original, name=action):
            operations.append(("core", (name, reference)))
            return operation(grant, reference, *args)

        monkeypatch.setattr(core, action, record)
    worker_trace = tmp_path / "private-worker-trace"
    run = subprocess.run

    def instrument(command, **kwargs):
        if command[0] == sys.executable and "run_tests" in command[-1]:
            command = [
                "strace",
                "-f",
                "-s",
                "4096",
                "-o",
                str(worker_trace),
                "-e",
                "trace=execve,write",
                *command,
            ]
        return run(command, **kwargs)

    monkeypatch.setattr(subprocess, "run", instrument)

    class Fixture:
        host = "claude"
        plugin = ROOT / "plugin"
        stock = Path("stock")
        stock_prompt = session.Host.stock_prompt
        command = ""

        def private(self, prompt, inputs, output, stock=True):
            if output == "proposal.json":
                assert list(inputs) == ["agreement.md"] and not stock
                return json.dumps(
                    PROPOSAL | {"private": {"secret-probe": "Integer currency units."}}
                )
            assert "define" in prompt
            if "selected.txt" in inputs:
                events.append(inputs["selected.txt"])
                return PUBLIC.replace("short README", "concise README")
            return inputs["approved.md"]

        def launch(self, work, prompt, plugin, mounts, output=subprocess.DEVNULL):
            if plugin == self.stock:
                assert prompt == "/manifest-dev:do /work/execution.md"
                command = f"""test ! -e /work/request
test ! -e /reply
test ! -e /qikly
test ! -e '{definition}'
cmp /work/execution.md - <<'DOC'
{PUBLIC.rstrip()}
DOC
printf '%s' '{BAD.decode()}' > candidate.py
echo fixture"""
            else:
                assert not list(work.iterdir())
                command = self.command
            return subprocess.Popen(
                [
                    "strace",
                    "-f",
                    "-s",
                    "4096",
                    "-o",
                    str(trace),
                    "-e",
                    "trace=%file,connect,sendto,sendmsg,write,writev",
                    *core.sandbox("--bind", str(work), "/work", "--chdir", "/work", *mounts),
                    "/bin/sh",
                    "-ec",
                    command,
                ],
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.DEVNULL,
            )

    def observed():
        lines = trace.read_text().splitlines()
        start = next(i for i, line in enumerate(lines) if 'execve("/bin/sh"' in line)
        return "\n".join(lines[start:])

    host = Fixture()
    monkeypatch.setattr(session, "confirm", lambda _: True)
    monkeypatch.setattr("builtins.input", lambda _: "AC-1.1")
    monkeypatch.setattr(session, "approve", lambda src, pub, proposal: pub == PUBLIC)
    db = tmp_path / "vault.db"
    store = adapter.Store(db)
    request = "/qikly-interop:manifest-prepare " + REF
    for command in (
        "echo prepared",
        "/qikly evaluate",
        "/qikly prepare other",
    ):
        host.command = command
        with pytest.raises((PermissionError, RuntimeError)):
            session.run(host, store, tmp_path, request)
        assert store.jobs() == []
    padded = json.dumps(["prepare", REF]).ljust(255)
    host.command = f"echo '{padded}' > /work/request; sleep 1"
    with pytest.raises(ValueError):
        session.run(host, store, tmp_path, request)
    assert not store.jobs() and not operations
    host.command = "/qikly prepare " + REF
    assert "Prepared" in session.run(host, store, tmp_path, request)
    assert store.get(REF)["execution"] == PUBLIC
    assert observe(observed(), [observed()], [], []) == "clean"
    assert operations == [("core", PREP)]
    session.run(host, store, tmp_path, "/manifest-dev:do " + REF)
    assert observe(observed(), [observed()], [], []) == "clean"
    store.close()
    store = adapter.Store(db)
    host.command = "/qikly evaluate"
    assert "Advisory" in session.run(host, store, tmp_path, "/qikly-interop:manifest-evaluate")
    assert len(events) == 1 and sha(BAD) in events[0] and "AC-1.2" not in events[0]
    trace_text = observed()
    assert '"/work/request", O_WRONLY' in trace_text and '"/reply", O_RDONLY' in trace_text
    assert operations == [("core", PREP), ("core", EVAL)]
    worker = worker_trace.read_text()
    assert worker.count('execve("/usr/bin/python3", ["/usr/bin/python3", "-IS"') == 2
    actual = []
    for line in worker.splitlines():
        if "def free_shipping" in line and (match := re.search(r'write\(\d+, (".*"), \d+', line)):
            payload = json.loads(match[1])
            if payload.startswith('["def '):
                actual.append(json.loads(payload))
    expected = [[BAD.decode(), PROPOSAL["signature"], [x]] for x in (100, 99)]
    assert observe(trace_text, [trace_text], actual, expected) == "clean"
    assert sha(BAD) in trace_text
    assert "secret-probe" in definition.read_text()
    assert "secret-probe" not in events[0]
    for probe, failure in (
        ("cat /source.md", "private read"),
        ("cat /usage-report", "transfer"),
        ("echo raw-failure >&2", "disclosure"),
    ):
        host.command = probe + " || true"
        with pytest.raises(RuntimeError):
            session.run(host, store, tmp_path, "/qikly-interop:manifest-evaluate")
        assert observe(observed(), [observed()], [], []) == failure
    assert operations == [("core", PREP), ("core", EVAL)]
    store.close()


def test_two_disagreements_and_stale_save(private, tmp_path, monkeypatch):
    from types import SimpleNamespace

    account = tmp_path / "account"
    monkeypatch.setenv("HOME", str(account))
    docs = account / ".manifest-dev/manifests"
    docs.mkdir(parents=True)
    definition = docs / (REF + ".md")
    source = (
        PUBLIC.replace("free_shipping(total)", "labels(items)")
        .replace(RULE, "Return a list of floor halves as strings.")
        .replace("free_shipping(120) returns True", "labels([6]) returns ['3']")
        .replace(
            "Include a usage example in README.md.",
            "An empty input returns an empty list. Include a usage example in README.md.",
        )
    )
    definition.write_bytes(source.encode())
    proposal = {
        "signature": "labels(items)",
        "private": {},
        "exposed": [[[6]]],
        "coverage": {
            "INV-G1": {"cases": [], "remaining": "network policy"},
            "AC-1.1": {"cases": [[[[2, 7]], ["1", "3"]]], "remaining": ""},
            "AC-1.2": {"cases": [[[[]], []]], "remaining": "usage example"},
        },
    }
    for call in ('labels(["(express)"])', "labels(\n [2, 7]\n)"):
        with pytest.raises(ValueError):
            adapter.projection(source + "\n" + call, proposal)
    job = freeze(definition, proposal)
    assert job["execution"] == source
    store = adapter.Store(tmp_path / "state.sqlite")
    store.put(REF, job)
    folder = tmp_path / (REF + "-delivery")
    folder.mkdir()
    delivery = folder / "candidate.py"
    delivery.write_bytes(MODULE)
    store.put("delivery:" + folder.name, {"job": sha(core.encode(job))})
    host = SimpleNamespace(host="claude")

    def invoke(host, request, grant, operation):
        assert grant == EVAL
        report = dict(
            agreement=sha(core.encode(job)),
            plan=job["identity"],
            revision=sha(MODULE),
            run="fixture",
            outcomes=["disagreement", "disagreement"],
        )
        store.put("result:fixture", report)
        return dict(run="fixture", obligations=adapter.findings(job, report))

    def amend(host, doc, instruction, extra):
        assert "AC-1.1" in extra["selected.txt"] and "AC-1.2" not in extra["selected.txt"]
        return doc.replace("short README", "concise README")

    def confirm(message):
        if message.startswith("Save as"):
            delivery.write_bytes(BAD)
        return True

    monkeypatch.setattr(session, "invoke", invoke)
    monkeypatch.setattr(session, "amend", amend)
    monkeypatch.setattr(session, "confirm", confirm)
    monkeypatch.setattr("builtins.input", lambda _: "AC-1.1")
    with pytest.raises(ValueError):
        session.run(host, store, tmp_path, "/qikly-interop:manifest-evaluate")
    assert delivery.read_bytes() == BAD
    assert list(docs.iterdir()) == [definition] and definition.read_bytes() == source.encode()
    store.close()


def test_evaluation_never_guesses_or_prepares(private, tmp_path, monkeypatch):
    from types import SimpleNamespace

    host = SimpleNamespace(host="codex")
    command = "$qikly-interop:manifest-evaluate"
    root = tmp_path / "state"
    root.mkdir()
    monkeypatch.setenv("HOME", str(tmp_path))
    definition = tmp_path / ".manifest-dev/manifests" / (REF + ".md")
    definition.parent.mkdir(parents=True)
    definition.write_bytes(private.read_bytes())
    store = adapter.Store(root / "state.db")
    assert "No job" in session.run(host, store, root, command)
    assert "valid private" in session.run(
        host, store, root, "$qikly-interop:manifest-prepare manifest-20261227-000000"
    )
    job = freeze(private)
    store.put(REF, job)
    assert "No delivery" in session.run(host, store, root, command)
    for suffix in ("first", "second"):
        directory = root / (REF + "-" + suffix)
        directory.mkdir()
        (directory / "candidate.py").write_bytes(BAD)
        store.put("delivery:" + directory.name, {"job": sha(core.encode(job))})
    prompts = []

    def refuse(prompt):
        prompts.append(prompt)
        return ""

    monkeypatch.setattr("builtins.input", refuse)
    with pytest.raises(ValueError):
        session.run(host, store, root, command)
    assert len(prompts) == 1 and "Select" in prompts[0]
    assert store.jobs() == [REF]
    store.close()
