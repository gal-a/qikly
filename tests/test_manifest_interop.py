"""Offline controls. Only the observer owns the probe strings and expected calls."""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1] / "interop"
TOOL = ROOT / "manifest.py"
MARKERS = ("secret-probe", "private-suite", "raw-failure", "usage-canary")


def observe(trace, channels, calls, expected):
    if not trace or "execve(" not in trace:
        return "missing observer"
    if any(name in trace for name in ("source.md", "review.json", "private-suite")):
        return "private read"
    if "usage-report" in trace or "connect(" in trace:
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
    target = (plugin / "skills/manifest/SKILL.md").read_text(encoding="utf-8")
    assert "manifest-dev" not in shared and "usage report" in shared
    assert "../BASELINE.md" in target and "manifest-dev" in target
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


def setup_job(tmp_path, monkeypatch):
    vault = tmp_path / "private"
    vault.mkdir(mode=0o700)
    monkeypatch.chdir(vault)
    kit = tmp_path / "kit"
    monkeypatch.setenv("QIKLY_PUBLIC_KIT", str(kit))
    manifest = kit / "manifest-dev"
    (manifest / ".claude-plugin").mkdir(parents=True)
    (manifest / ".claude-plugin/plugin.json").write_text('{"version":"16.0.0"}')
    for skill in ("do", "define", "figure-out"):
        folder = manifest / "skills" / skill
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text(f"---\nname: {skill}\n---\n")
    # Probe the actual namespace from a descendant. The kit contains no expected answers.
    shutil.copytree(ROOT / "plugin", kit / "qikly-interop")
    agent = kit / "agent"
    agent.write_text(f"""#!/bin/sh
set -eu
test ! -e '{vault}'
test ! -e /proc/1/root'{vault}'
test ! -e /kit/../private
test -z "${{QIKLY_PUBLIC_KIT:-}}"
test ! -e /work/candidate.py
test ! -e /work/prior
touch /work/prior
cat "$2" > /work/transcript
if [ "$1" = manifest ]; then
  grep -q BASELINE.md /kit/qikly-interop/skills/manifest/SKILL.md
  grep -q qikly/1 /kit/qikly-interop/skills/BASELINE.md
  printf "qikly/1 %s" "$(cat "$2")" > /work/request
fi
""")
    agent.chmod(0o700)
    review = {
        "author": "define",
        "interface": "free_shipping(total)",
        "questions": {},
        "private": {
            "secret-probe": "Exercise the boundary.",
            "private-suite": "Integer currency units.",
        },
        "exposed": [["AC-1.1", "free_shipping(120)", [120]]],
        "coverage": {
            "AC-1.1": {"cases": [[[100], True], [[99], False]], "remaining": ""},
            "INV-G1": {"cases": [], "remaining": "network policy"},
            "AC-1.2": {"cases": [], "remaining": "read the guide"},
        },
    }
    source = PUBLIC.replace("Exercise the boundary.", "secret-probe").replace(
        "Integer currency units.", "private-suite"
    )
    Path("source.md").write_text(source)
    Path("execution.md").write_text(PUBLIC)
    Path("review.json").write_text(json.dumps(review))
    Path("usage-report").write_text("usage-canary")
    return review


def invoke(*args, ok=True, trace=None):
    cmd = [sys.executable, "-I", str(TOOL), *args]
    if trace:
        cmd = [
            "strace",
            "-f",
            "-s",
            "4096",
            "-o",
            str(trace),
            "-e",
            "trace=%file,connect,sendto,sendmsg,write,writev",
            *cmd,
        ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    output = result.stdout + result.stderr
    assert (result.returncode == 0) == ok, output
    assert not any(m in output for m in MARKERS)
    if not ok:
        assert "Unavailable" in output and "Traceback" not in output
    if ok:
        assert not result.stderr
    return output


@pytest.mark.skipif(sys.platform != "linux", reason="Linux namespace integration")
def test_definition(tmp_path, monkeypatch):
    review = setup_job(tmp_path, monkeypatch)
    baseline = invoke("inspect")
    assert "INV-G1" in baseline and "AC-1.2" in baseline
    for before, after in [
        ("Shipping", "secret-probe"),
        (RULE, "Return False."),
        ("AC-1.1", "AC-1.9"),
        ("AC-1.2", "AC-1.1"),
        ("Authority: hard", "Authority: soft"),
        ("Judgment gate.", ""),
        ("**Outcome:**", "**Other:**"),
        ("# Definition:", "phase:"),
        ("free_shipping(120)", "free_shipping(130)"),
    ]:
        Path("execution.md").write_text(PUBLIC.replace(before, after))
        invoke("inspect", ok=False)
    Path("execution.md").write_text(PUBLIC)
    Path("source.md").write_text(PUBLIC)
    review.update(author="unchanged", private={})
    Path("review.json").write_text(json.dumps(review))
    invoke("inspect")
    assert Path("execution.md").read_text() == PUBLIC
    for invalid in ({"questions": {"Equality?": ""}}, {"coverage": {}}, {"extra": "raw-failure"}):
        Path("review.json").write_text(json.dumps(review | invalid))
        invoke("inspect", ok=False)
    for field in ("phase", "verify"):
        for name in ("source.md", "execution.md"):
            Path(name).write_text(PUBLIC + f"\n- **{field}:** legacy\n")
        Path("review.json").write_text(json.dumps(review))
        invoke("inspect", ok=False)
    for name in ("source.md", "execution.md"):
        Path(name).write_text(PUBLIC)
    for bad in ("120", [110], [True]):
        Path("review.json").write_text(
            json.dumps(review | {"exposed": [["AC-1.1", "free_shipping(120)", bad]]})
        )
        invoke("inspect", ok=False)
    review["coverage"]["AC-1.1"]["cases"][0][0] = [120]
    Path("review.json").write_text(json.dumps(review))
    invoke("inspect", ok=False)
    Path("execution.md").unlink()
    Path("execution.md").symlink_to("source.md")
    invoke("inspect", ok=False)
    invoke("prepare", "raw-failure", ok=False)
    invoke("route", "prepare", "secret-probe", ok=False)


@pytest.mark.skipif(sys.platform != "linux", reason="Linux namespace integration")
def test_delivery(tmp_path, monkeypatch):
    review = setup_job(tmp_path, monkeypatch)
    token = invoke("inspect").split()[1]
    kit = Path(os.environ["QIKLY_PUBLIC_KIT"])
    with monkeypatch.context() as m:
        m.delenv("QIKLY_PUBLIC_KIT")
        invoke("prepare", token, ok=False)
    if not os.environ.get("QIKLY_LIVE"):
        # Hosts without namespaces must refuse. A live release run requires the observer too.

        if (
            not shutil.which("bwrap")
            or subprocess.run(
                [
                    "bwrap",
                    "--unshare-all",
                    "--ro-bind",
                    "/usr",
                    "/usr",
                    "--symlink",
                    "usr/lib",
                    "/lib",
                    "--symlink",
                    "usr/lib64",
                    "/lib64",
                    "/usr/bin/true",
                ]
            ).returncode
        ):
            invoke("prepare", token, ok=False)
            assert not list(Path().glob("job-*"))
            return
    trace = tmp_path / "trace"
    receipt = invoke("route", "prepare", token, trace=trace)
    job = receipt.split()[-1]
    assert_role(trace, Path(receipt.split()[1]))
    assert len(job) == 64
    frozen = Path(f"job-{job}.json")
    raw = frozen.read_bytes()
    plan = json.loads(raw)["inputs"]
    assert plan["execution"] == PUBLIC and plan["source"] == Path("source.md").read_text()
    assert plan["task"]["acceptance_criteria"] == [
        "AC-1.1 [100] returns True",
        "AC-1.1 [99] returns False",
    ]
    assert plan["review"] == review
    for _ in range(2):
        work = Path(invoke("code", job, trace=trace).split()[1])
        assert (work / "transcript").read_text() == PUBLIC
        assert_role(trace, work)
    baseline = kit / "qikly-interop/skills/BASELINE.md"
    original_rules = baseline.read_text()
    baseline.write_text("incompatible")
    invoke("route", "prepare", token, ok=False)
    baseline.write_text(original_rules)
    original = (kit / "agent").read_text()
    (kit / "agent").write_text("#!/bin/sh\necho raw-failure >&2\nexit 1\n")
    invoke("code", job, ok=False, trace=trace)
    assert_role(trace, None, verdict="disclosure")
    for action, failure in [
        ("cat /source.md >/dev/null 2>&1 || true", "private read"),
        ("cat /usage-report >/dev/null 2>&1 || true", "transfer"),
    ]:
        (kit / "agent").write_text(original + action + "\n")
        work = Path(invoke("code", job, trace=trace).split()[1])
        assert_role(trace, work, verdict=failure)
    (kit / "agent").write_text(original + 'echo amendment >> "$2"\n')
    invoke("code", job, ok=False)
    (kit / "agent").write_text(original)
    candidate = Path("candidate.py")
    for source, expected in [(GOOD, ["matched", "matched"]), (BAD, ["disagreement", "matched"])]:
        candidate.write_bytes(source)
        output = invoke("route", "evaluate", job, sha(source), trace=trace)
        result = output.split("advisory ")[1].split()[0]
        evidence = Path(f"result-{result}.json")
        assert json.loads(evidence.read_bytes()) == {
            "job": job,
            "revision": sha(source),
            "statuses": {"AC-1.1": expected},
        }
        assert candidate.read_bytes() == source
        assert_role(trace, Path(output.split()[1]), source)
        assert trace.read_text().count('execve("/usr/bin/python3", ["/usr/bin/python3", "-IS"') == 2
    prior = evidence.read_bytes()
    # A fresh worker must produce the same observation even after an interrupted save.
    import runpy

    tool = runpy.run_path(str(TOOL))

    def interrupt(*args):
        raise KeyboardInterrupt

    with monkeypatch.context() as m:
        m.setattr(os, "replace", interrupt)
        with pytest.raises(KeyboardInterrupt):
            tool["evaluate"](job, sha(BAD))
    assert evidence.read_bytes() == prior and evidence.stat().st_nlink == 1
    assert result in invoke("evaluate", job, sha(BAD))
    assert evidence.read_bytes() == prior
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(2) as pool:
        outputs = list(pool.map(lambda _: invoke("evaluate", job, sha(BAD)), range(2)))
    assert all(result in output for output in outputs)
    assert evidence.read_bytes() == prior
    invoke("evaluate", job, sha(GOOD), ok=False)
    invoke("select", result, "INV-G1", ok=False)
    amendment = Path(invoke("select", result, "AC-1.1").split()[-1])
    selection = (amendment / "selected.txt").read_text()
    assert RULE in selection and "AC-1.2" not in selection and sha(BAD) in selection
    assert (amendment / "execution.md").read_text() == PUBLIC
    for mutation in (PUBLIC.replace("AC-1.1", "AC-1.9"), PUBLIC.replace(RULE, "Other rule.")):
        Path("execution.md").write_text(mutation)
        invoke("select", result, "AC-1.1", ok=False)
    Path("execution.md").write_text(PUBLIC)
    candidate.write_bytes("# coding: ascii\n# £\n".encode() + GOOD)
    assert "Evidence unavailable" in invoke("evaluate", job, sha(candidate.read_bytes()))
    candidate.write_bytes(b"import os\nos._exit(0) # raw-failure")
    assert "Evidence unavailable" in invoke("evaluate", job, sha(candidate.read_bytes()))
    invoke("select", result, "AC-1.1", ok=False)
    frozen.write_bytes(raw + b" ")
    invoke("evaluate", job, sha(candidate.read_bytes()), ok=False)
    frozen.write_bytes(raw)
    question = "Do orders of exactly 100 qualify?"
    ambiguous = "Free shipping above the threshold of 100. Equality is open."
    for name in ("source.md", "execution.md"):
        path = Path(name)
        path.write_text(path.read_text().replace(RULE, ambiguous))
    review["questions"] = {question: ""}
    Path("question.txt").write_text(question)
    Path("review.json").write_text(json.dumps(review))
    invoke("prepare", token, ok=False)
    work = Path(invoke("clarify", sha(question.encode()), trace=trace).split()[1])
    assert_role(trace, work)
    assert (work / "transcript").read_text() == question
    review["questions"][question] = RULE
    Path("review.json").write_text(json.dumps(review))
    invoke("inspect", ok=False)
    Path("execution.md").write_text(PUBLIC)
    review["private"][ambiguous] = RULE
    Path("review.json").write_text(json.dumps(review))
    invoke("clarify", sha(question.encode()), ok=False)
    metadata = kit / "manifest-dev/.codex-plugin"
    metadata.mkdir()
    (metadata / "plugin.json").write_text('{"version":"15.0.0"}')
    new_token = invoke("inspect").split()[1]
    invoke("prepare", new_token, ok=False)
    (metadata / "plugin.json").write_text('{"version":"16.0.0"}')
    (kit / "manifest-dev/.claude-plugin/plugin.json").unlink()
    new_job = invoke("prepare", new_token).split()[1]
    assert new_job != job
    assert evidence.read_bytes() == prior and frozen.read_bytes() == raw


def assert_role(trace, work, source=None, verdict="clean"):
    # Trace from exec into the isolated role through descendants, excluding the trusted parent.
    records = trace.read_text().splitlines()
    start = next(i for i, line in enumerate(records) if 'execve("/kit/agent"' in line)
    parent = records[0].split()[0]
    events = "\n".join(line for line in records[start:] if line.split()[0] != parent)
    channels = [path.read_text() for path in work.iterdir()] if work else []
    calls = []
    for line in records:
        if (
            "def free_shipping" in line
            and line.split()[0] == parent
            and (match := re.search(r'write\(\d+, (".*"), \d+', line))
        ):
            payload = json.loads(match[1])
            if payload.startswith('["def '):
                calls.append(json.loads(payload))
    expected = (
        [[source.decode(), "free_shipping(total)", [arg]] for arg in (100, 99)] if source else []
    )
    assert observe(events, channels + [events], calls, expected) == verdict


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
