"""Private operator CLI. Start with python -I from a dedicated, owner-only job directory."""

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

HEX = re.compile("[0-9a-f]{64}")
GATE = re.compile(r"^(### INV-[A-Z0-9.-]+|#### AC-\d+\.\d+) — \S.*$", re.M)
KIND = re.compile(r"^(Judgment|Deterministic) gate\.$", re.M)
AUTH = re.compile(r"^Authority: (?:hard|working)\b.+$", re.M)
LIMIT = 256 * 1024


def require(condition):
    if not condition:
        raise ValueError


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return json.dumps(value, sort_keys=True, allow_nan=False).encode()


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def read(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= LIMIT)
        data = stream.read(LIMIT + 1)
        require(0 < len(data) == info.st_size)
        return data


def save(prefix, record):
    # Publish complete immutable records only. No mutable "latest" pointer on resume.
    data = encode(record)
    require(len(data) <= LIMIT)
    key = digest(data)
    path = Path(f"{prefix}-{key}.json")
    with tempfile.NamedTemporaryFile(dir=".", delete=False) as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)
    return key


def gates(text):
    require(text.startswith("# Definition: ") and "\r" not in text)
    require(not re.search(r"(?im)^\s*(?:[-*] )?[*_`]*(?:verify:|phase:|PG-)", text))
    require("The change stops at what this Manifest authorized" not in text)
    sections = re.findall(r"^## (.*)$", text, re.M)
    expected = ["1. Intent", "3. Deliverables"]
    if "2. Invariants" in sections:
        expected.insert(1, "2. Invariants")
    if "4. Assumptions & Notes" in sections:
        expected.append("4. Assumptions & Notes")
    require(sections == expected)
    intent = text.split("## 1. Intent\n")[1].split("\n## ")[0]
    for field in ("Outcome", "Problem", "Appetite", "Out of bounds"):
        require(len(re.findall(rf"^- \*\*{field}:\*\* \S.*$", intent, re.M)) == 1)
    headers = list(GATE.finditer(text))
    require(len(headers) == len(AUTH.findall(text)) == len(KIND.findall(text)))
    claims = {}
    delivery = None
    deliveries = set()
    for heading in re.finditer(r"^#{2,} .*$", text, re.M):
        title = heading[0]
        if title.startswith("## "):
            section = title[3:]
            continue
        if match := re.fullmatch(r"### Deliverable (\d+): .+", title):
            require(section == "3. Deliverables" and match[1] not in deliveries)
            delivery = match[1]
            deliveries.add(delivery)
            continue
        gate = GATE.fullmatch(title)
        require(gate)
        key = gate[1].split()[1]
        require(key not in claims)
        if key.startswith("INV-"):
            require(section == "2. Invariants")
        else:
            require(section == "3. Deliverables" and key.startswith(f"AC-{delivery}."))
        body = re.split(r"^##", text[heading.end() :], maxsplit=1, flags=re.M)[0].strip()
        authority = AUTH.match(body)
        kind = KIND.search(body)
        require(authority and kind and kind.end() == len(body))
        claim = body[authority.end() : kind.start()].strip()
        require(claim and not claim.startswith(("Check:", "Evidence:", "Why:")))
        claims[key] = [authority[0], kind[0], claim]
    require(deliveries and all(any(k.startswith(f"AC-{d}.") for k in claims) for d in deliveries))
    return claims


def inputs():
    source = read("source.md").decode()
    public = read("execution.md").decode()
    review = json.loads(read("review.json"), object_pairs_hook=unique)
    require(set(review) == {"author", "private", "questions", "interface", "exposed", "coverage"})
    require(review["author"] == ("unchanged" if source == public else "define"))
    original, claims = gates(source), gates(public)
    require(list(original) == list(claims) and set(claims) == set(review["coverage"]))
    for key in claims:
        require(original[key][:2] == claims[key][:2])
    # Only the trusted author can decide semantic equivalence. Bind approval to both entire texts.
    require(isinstance(review["private"], dict))
    mapped = source
    for secret, replacement in review["private"].items():
        require(secret.strip() and secret in source and secret not in public)
        require(all(other == secret or other not in secret for other in review["private"]))
        mapped = mapped.replace(secret, replacement)
    require(mapped == public)
    signature = review["interface"]
    require(re.fullmatch(r"[a-zA-Z]\w*\([a-zA-Z]\w*(?:, [a-zA-Z]\w*)*\)", signature, re.ASCII))
    require(signature in public and signature in source)
    compile(f"def {signature}: pass", "<interface>", "exec")
    require(isinstance(review["questions"], dict))
    for question, decision in review["questions"].items():
        require(question.strip() and decision.strip() and decision in public)
    require(isinstance(review["exposed"], list))

    def check_args(args):
        require(isinstance(args, list) and len(args) == 1 + signature.count(","))
        require(all(type(arg) is int for arg in args))

    exposed = []
    for key, example, args in review["exposed"]:
        require(example.strip() and example in original[key][2] and example in claims[key][2])
        check_args(args)
        require(example == signature.split("(")[0] + "(" + ", ".join(map(str, args)) + ")")
        require(review["coverage"][key]["cases"])
        exposed.append(args)
    cases = []
    for key, entry in review["coverage"].items():
        require(set(entry) == {"cases", "remaining"} and isinstance(entry["cases"], list))
        require(
            isinstance(entry["remaining"], str) and (entry["cases"] or entry["remaining"].strip())
        )
        for args, expected in entry["cases"]:
            check_args(args)
            require(type(expected) in (bool, int))
            require(args not in exposed)
            require(
                all(old != args or encode(value) == encode(expected) for _, old, value in cases)
            )
            cases.append([key, args, expected])
    require(cases)
    task = {
        "task_id": "MANIFEST",
        "interface": {"integration_functions": [signature]},
        "requirements": [claims[k][2] for k in claims if review["coverage"][k]["cases"]],
        "acceptance_criteria": [f"{key} {args} returns {value}" for key, args, value in cases],
    }
    return dict(source=source, execution=public, review=review, task=task, cases=cases)


def validate(plan):
    import qikly
    import yaml
    from qikly.validate import check_task

    with tempfile.TemporaryDirectory(dir=".") as tmp:
        task = Path(tmp, "MANIFEST.yaml")
        task.write_text(yaml.safe_dump(plan["task"]), encoding="utf-8")
        errors, _ = check_task(task)
        require(not errors)
    return qikly.__version__


def environment():
    return {
        "grader": digest(Path(__file__).read_bytes()),
        "python": digest(Path("/usr/bin/python3").read_bytes()),
        "isolation": digest(Path("/usr/bin/bwrap").read_bytes()),
        "kernel": list(os.uname())[2:],
        "operator": sys.version,
    }


def sandbox(*mounts):
    return [
        "/usr/bin/bwrap",
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--clearenv",
        "--setenv",
        "PATH",
        "/usr/bin",
        "--setenv",
        "HOME",
        "/tmp",
        "--ro-bind",
        "/usr",
        "/usr",
        "--tmpfs",
        "/usr/local",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--symlink",
        "usr/bin",
        "/bin",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--tmpfs",
        "/tmp",
        *mounts,
    ]


def capability():
    kit = Path(os.environ["QIKLY_PUBLIC_KIT"]).resolve(strict=True)
    require(not kit.is_relative_to(Path.cwd()) and not Path.cwd().is_relative_to(kit))
    require(not Path.cwd().is_relative_to("/usr"))
    require(not kit.is_relative_to("/usr"))
    manifest = kit / "manifest-dev"
    metadata = [manifest / name / "plugin.json" for name in (".claude-plugin", ".codex-plugin")]
    versions = {json.loads(read(path))["version"] for path in metadata if path.exists()}
    require(versions == {"16.0.0"} and os.access(kit / "agent", os.X_OK))
    for skill in ("define", "do", "figure-out"):
        require(f"name: {skill}\n" in read(manifest / "skills" / skill / "SKILL.md").decode())
    subprocess.run(
        sandbox() + ["/usr/bin/true"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=5,
        check=True,
    )
    return kit


def launch(role, document):
    kit = capability()
    if role == "manifest":
        installed = kit / "qikly-interop/skills"
        expected = Path(__file__).parent / "plugin/skills"
        for name in ("BASELINE.md", "manifest/SKILL.md"):
            require(read(installed / name) == read(expected / name))
    # Never remount a previous session's writes, even on retry.
    work = Path(tempfile.mkdtemp(prefix=role + "-", dir=".")).resolve()
    (work / "input.md").write_text(document, encoding="utf-8")
    cmd = sandbox("--ro-bind", str(kit), "/kit", "--bind", str(work), "/work", "--chdir", "/work")
    subprocess.run(
        cmd + ["/kit/agent", role, "/work/input.md"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=3600,
        check=True,
    )
    require(read(work / "input.md") == document.encode())
    print(role, work.name)
    return work


def route(request):
    require(re.fullmatch(r"prepare [a-f0-9]{64}|evaluate [a-f0-9]{64} [a-f0-9]{64}", request))
    work = launch("manifest", request)
    require(read(work / "request").decode().strip() == "qikly/1 " + request)
    # The operator already chose the exact operation. Never dispatch model-supplied arguments.
    main(*request.split())


def current(job):
    require(HEX.fullmatch(job))
    data = read(f"job-{job}.json")
    require(digest(data) == job)
    plan = json.loads(data)
    require(encode(plan["inputs"]) == encode(inputs()) and plan["environment"] == environment())
    require(plan["qikly"] == validate(plan["inputs"]))
    return plan["inputs"]


# This process receives a single call, never its expected answer or the grader.
WORKER = """
import ast, json, sys
source, signature, args = json.load(sys.stdin)
tree = ast.parse(source.encode('utf-8'))
allowed = (ast.Module, ast.FunctionDef, ast.arguments, ast.arg, ast.Return,
           ast.Name, ast.Load, ast.Store, ast.Assign, ast.Constant, ast.If, ast.IfExp,
           ast.Compare, ast.cmpop, ast.BinOp, ast.operator, ast.UnaryOp, ast.unaryop,
           ast.BoolOp, ast.boolop, ast.Expr)
if any(not isinstance(n, allowed) for n in ast.walk(tree)):
    sys.exit(2)
functions = [n for n in tree.body if isinstance(n, ast.FunctionDef)]
if len(functions) != 1 or any(not isinstance(n, (ast.FunctionDef, ast.Expr)) for n in tree.body):
    sys.exit(2)
fn = functions[0]
if (fn.decorator_list or fn.args.vararg or fn.args.kwarg or fn.args.kwonlyargs
        or fn.args.posonlyargs or fn.args.defaults
        or fn.name + "(" + ", ".join(a.arg for a in fn.args.args) + ")" != signature):
    sys.exit(2)
scope = {}
exec(compile(tree, "<candidate>", "exec"), scope)
value = scope[fn.name](*args)
if type(value) not in (int, bool):
    sys.exit(2)
print(json.dumps(value))
"""


def call(source, signature, args):
    cmd = sandbox() + [
        "/usr/bin/prlimit",
        "--cpu=2",
        "--as=134217728",
        "--core=0",
        "--",
        "/usr/bin/python3",
        "-IS",
        "-c",
        WORKER,
    ]
    try:
        result = subprocess.run(
            cmd,
            input=encode([source, signature, args]),
            timeout=5,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=True,
        )
        value = json.loads(result.stdout)
        if type(value) in (int, bool):
            return value
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def evaluate(job, revision):
    plan = current(job)
    source = read("candidate.py")
    require(digest(source) == revision)
    statuses = {}
    for key, args, expected in plan["cases"]:
        value = call(source.decode(), plan["review"]["interface"], args)
        status = (
            "unavailable"
            if value is None
            else ("matched" if encode(value) == encode(expected) else "disagreement")
        )
        statuses.setdefault(key, []).append(status)
    current(job)
    require(source == read("candidate.py"))
    result = save("result", dict(job=job, revision=revision, statuses=statuses))
    print("qikly advisory", result, "candidate", revision)
    for key, outcomes in statuses.items():
        print(key, len(outcomes) - outcomes.count("unavailable"), "observed of", len(outcomes))
        if "unavailable" in outcomes:
            print(key, "Evidence unavailable. Check the interface and isolation.")
        if "disagreement" in outcomes:
            print(
                key,
                "Return value differs. Review the public rule, candidate and possible test error.",
            )
        if set(outcomes) == {"matched"}:
            print(key, "Matched exercised cases only.")


def select(result, *keys):
    require(HEX.fullmatch(result) and keys and len(set(keys)) == len(keys))
    raw = read(f"result-{result}.json")
    require(digest(raw) == result)
    report = json.loads(raw)
    plan = current(report["job"])
    require(digest(read("candidate.py")) == report["revision"])
    claims = gates(plan["execution"])
    lines = [
        "Owner selected comments for /define on a private copy of execution.md.",
        "Candidate " + report["revision"],
        "Execution " + digest(plan["execution"].encode()),
        "Keep the agreed rule. Scope a correction only after checking the discrepancy.",
        "No authority to change hard requirements, execute or publish.",
    ]
    for key in keys:
        require("disagreement" in report["statuses"][key])
        lines.extend(
            [
                key,
                *claims[key],
                "The observed return differed from the specified result. Check the rule and test before attributing a defect.",
            ]
        )
    work = Path(tempfile.mkdtemp(prefix="amend-", dir="."))
    (work / "execution.md").write_text(plan["execution"], encoding="utf-8")
    (work / "selected.txt").write_text("\n".join(lines), encoding="utf-8")
    print("Private /define input", work.name)


def main(action, *args):
    os.umask(0o077)
    here = Path.cwd().stat()
    require(here.st_uid == os.getuid() and not here.st_mode & 0o077)
    if action == "route":
        route(" ".join(args))
    elif action == "inspect" and not args:
        plan = inputs()
        print("review", digest(encode(plan)))
        for key, entry in plan["review"]["coverage"].items():
            if entry["remaining"]:
                print(key, "includes work left to Manifest Dev")
    elif action == "clarify" and len(args) == 1:
        question = read("question.txt")
        require(digest(question) == args[0] and question.strip())
        review = json.loads(read("review.json"), object_pairs_hook=unique)
        require(review["questions"].get(question.decode().strip()) == "")
        require(all(secret not in question.decode() for secret in review["private"]))
        launch("figure-out", question.decode())
    elif action == "prepare" and len(args) == 1:
        plan = inputs()
        require(digest(encode(plan)) == args[0])
        capability()
        job = save("job", dict(inputs=plan, qikly=validate(plan), environment=environment()))
        print("prepared", job)
    elif action == "code" and len(args) == 1:
        launch("do", current(args[0])["execution"])
    elif action == "evaluate" and len(args) == 2:
        evaluate(*args)
    elif action == "select" and len(args) >= 2:
        select(*args)
    else:
        raise ValueError


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except (Exception, KeyboardInterrupt):
        sys.exit(
            "Unavailable. Check the private inputs, owner decisions, revision, qikly and isolated runtime. Retry with current IDs or use ordinary Manifest Dev."
        )
