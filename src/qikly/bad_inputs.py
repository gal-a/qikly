"""
`qikly --bad-inputs`: break valid inputs in small mechanical ways and see which
broken inputs your code still accepts.

    qikly --bad-inputs target=parser:parse seeds=samples/
    qikly --bad-inputs my_check.yaml

Take valid inputs (the seeds). Apply small edits from a catalog: insert,
replace, delete or duplicate something. Run your code on every edited input.
An edited input your code ACCEPTS is not automatically a bug: a lenient but
correct parser accepts many of them. So the report says what was accepted and,
only when you also name a reference implementation that REJECTS it, calls it a
candidate for you to check by hand.

No model call is made anywhere. Nothing of yours is modified: the edited inputs
are written to a temporary folder and your code is only imported and called.

## Rejection contract

* Rejected: the call raises one of the exception names you give
  (default ValueError; a subclass of a named class counts).
* Accepted: the call returns normally, whatever it returns. Code that signals
  rejection by returning a value needs a small wrapper that raises instead.
* Any other exception is reported as "other error", a worker that dies as
  "crashed" and a call that runs past the time limit as "timeout". None of
  those is ever counted as accepted.

## Isolation

The regular expressions in a catalog are untrusted input once anyone can add an
entry, so the edited inputs are built in a subprocess with a time limit. The
edited inputs travel in a JSON file, never on a command line or a text pipe,
because a NUL cannot be passed in argv and a text pipe rewrites CR on Windows.
Your code runs in a worker subprocess that does not write bytecode, so importing it leaves no
__pycache__ in your project, with one time limit per input; a hang or a
crash costs one input, not the run. Results are written to a file as they
arrive.

This file uses only the standard library at import time, because it is also
run by path, in isolated mode, as the build and worker subprocess. YAML is read
only by the parent, and only when a catalog file is given.
"""
import functools
import importlib
import importlib.util
import json
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime

OPS = ("insert", "replace", "delete", "duplicate")
WHERES = ("start", "end", "before", "after")
EXPECTED = ("reject", "report_only")

# The first matches only, so an input is edited near its start more than near
# its end. Kept as it was in the prototype this was ported from, and said here
# rather than hidden.
CAP_PER_SEED_PER_ENTRY = 20
MAX_VARIANTS = 100000
MAX_SEED_BYTES = 64 * 1024
DEFAULT_TIMEOUT = 5
BUILD_TIMEOUT = 180
FIRST_RESULT_GRACE = 30
MAX_WORKER_RESTARTS = 200
EXAMPLES_PER_FAMILY = 5
MAX_FAMILIES_SHOWN = 15
# A target that accepts this share of the edited inputs (and there are at least this many) is probably not
# rejecting anything by raising, so a family-by-family list would only repeat every edit.
ACCEPTS_ALMOST_ALL = 0.95
ACCEPTS_ALMOST_ALL_MIN_VARIANTS = 20


class BadInputsError(Exception):
    """Something the user can fix: a bad catalog, a target that will not load."""


# --------------------------------------------------------------------------
# Catalog
# --------------------------------------------------------------------------

def starter_catalog():
    """
    The generic families, written once and fixed: C0 control characters (and
    DEL) at a few positions, one delimiter deleted or doubled, and a leading
    zero before a digit. They know nothing about any format, so every entry is
    report_only: no rule says the edited input is invalid for every format.
    """
    items = []
    controls = [chr(c) for c in range(0x20) if c != 0x0A] + [chr(0x7F)]
    for ch in controls:
        label = "control %02X" % ord(ch)
        items.append({"name": label + " at end", "op": "insert", "where": "end",
                      "regex": "", "text": ch})
        items.append({"name": label + " after =", "op": "insert", "where": "after",
                      "regex": "=", "text": ch})
        items.append({"name": label + " after first character of a line", "op": "insert",
                      "where": "after", "regex": "^.", "text": ch})
    for ch in "\"'[]{}=.,-:/":
        items.append({"name": "delete " + ch, "op": "delete", "regex": re.escape(ch), "text": ""})
        items.append({"name": "duplicate " + ch, "op": "duplicate", "regex": re.escape(ch), "text": ""})
    items.append({"name": "leading zero before a digit", "op": "insert", "where": "before",
                  "regex": r"\d", "text": "0"})
    for item in items:
        item["expected"] = "report_only"
    return items


def entry_problem(item):
    """Why one catalog entry is unusable, or None."""
    if not isinstance(item, dict):
        return "is not a mapping"
    name = item.get("name")
    if not isinstance(name, str) or not name.strip():
        return "has no name"
    if item.get("op") not in OPS:
        return "op must be one of %s" % ", ".join(OPS)
    if not isinstance(item.get("text", ""), str):
        return "text must be a string"
    expected = item.get("expected", "report_only")
    if expected not in EXPECTED:
        return "expected must be reject or report_only"
    example = item.get("example")
    if example is not None and not (
            isinstance(example, dict) and isinstance(example.get("seed"), str)
            and isinstance(example.get("result"), str)):
        return "example must be a mapping with a seed and a result, both strings"
    if item["op"] == "insert" and item.get("where") not in WHERES:
        return "an insert needs where: one of %s" % ", ".join(WHERES)
    needs_regex = item["op"] != "insert" or item.get("where") in ("before", "after")
    if needs_regex:
        rx = item.get("regex")
        if not isinstance(rx, str) or not rx:
            return "needs a regex"
        try:
            re.compile(rx, re.M)
        except re.error as exc:
            return "regex does not compile (%s)" % exc
    return None


def check_catalog(items):
    """Raise BadInputsError naming every unusable entry, and any repeated name."""
    problems, seen = [], set()
    for number, item in enumerate(items, 1):
        why = entry_problem(item)
        if why:
            label = item.get("name") if isinstance(item, dict) and item.get("name") else "#%d" % number
            problems.append("entry %s: %s" % (label, why))
            continue
        if item["name"] in seen:
            problems.append("entry %s: the name is used twice" % item["name"])
        seen.add(item["name"])
    if problems:
        raise BadInputsError("The catalog has %d problem(s):\n  %s" % (len(problems), "\n  ".join(problems)))
    return items


def load_catalog(path):
    """Entries from a YAML or JSON file: a list, or a mapping with an `entries` list."""
    import yaml

    try:
        with open(path, encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
    except OSError as exc:
        raise BadInputsError("Cannot read the catalog %s: %s" % (path, exc))
    except yaml.YAMLError as exc:
        raise BadInputsError("The catalog %s is not valid YAML or JSON: %s" % (path, exc))
    if isinstance(data, dict) and isinstance(data.get("entries"), list):
        data = data["entries"]
    if not isinstance(data, list):
        raise BadInputsError("The catalog %s must be a list of entries, or a mapping with an "
                             "`entries` list." % path)
    return data


# --------------------------------------------------------------------------
# Building the edited inputs (pure, and run in a subprocess)
# --------------------------------------------------------------------------

def apply_entry(seed, item):
    """The edited versions of one seed under one entry, at most the cap, never equal to the seed."""
    out = []
    op, rx, text = item.get("op"), item.get("regex") or "", item.get("text") or ""
    if op == "insert" and item.get("where") == "start":
        out.append(text + seed)
    elif op == "insert" and item.get("where") == "end":
        out.append(seed + text)
    else:
        for m in list(re.finditer(rx, seed, re.M))[:CAP_PER_SEED_PER_ENTRY]:
            a, b = m.span()
            if op == "insert":
                out.append(seed[:a] + text + seed[a:] if item.get("where") == "before"
                           else seed[:b] + text + seed[b:])
            elif op == "replace":
                out.append(seed[:a] + text + seed[b:])
            elif op == "delete":
                out.append(seed[:a] + seed[b:])
            else:
                out.append(seed[:b] + seed[a:b] + seed[b:])
    return [o for o in out if o != seed][:CAP_PER_SEED_PER_ENTRY]


def build_variants(seeds, items):
    """
    Every distinct edited input, each with the entries that produced it. An
    input two entries both produce is one variant attributed to both, so a
    count of variants is a count of distinct inputs, not of edits.
    """
    index, variants = {}, []
    for si, seed in enumerate(seeds):
        for ii, item in enumerate(items):
            for edited in apply_entry(seed, item):
                key = (si, edited)
                if key in index:
                    variants[index[key]]["entries"].append(ii)
                    continue
                index[key] = len(variants)
                variants.append({"id": len(variants), "seed": si, "text": edited, "entries": [ii]})
                if len(variants) > MAX_VARIANTS:
                    raise BadInputsError(
                        "More than %d edited inputs. Use fewer or shorter seeds, or a smaller "
                        "catalog." % MAX_VARIANTS)
    return variants


def _build_main(in_path, out_path):
    with open(in_path, encoding="utf-8") as handle:
        data = json.load(handle)
    try:
        variants = build_variants(data["seeds"], data["items"])
    except BadInputsError as exc:
        with open(out_path, "w", encoding="utf-8") as handle:
            json.dump({"error": str(exc)}, handle)
        return 0
    with open(out_path, "w", encoding="utf-8") as handle:
        json.dump({"variants": variants}, handle)
    return 0


def build_in_subprocess(seeds, items, python=None, timeout=BUILD_TIMEOUT):
    """build_variants in an isolated subprocess with a time limit (catalog regexes are untrusted)."""
    with tempfile.TemporaryDirectory(prefix="qikly-bad-build-") as tmp:
        in_path, out_path = os.path.join(tmp, "in.json"), os.path.join(tmp, "out.json")
        with open(in_path, "w", encoding="utf-8") as handle:
            json.dump({"seeds": seeds, "items": items}, handle)
        proc = _start([python or sys.executable, "-I", os.path.abspath(__file__), "build", in_path, out_path])
        try:
            proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_tree(proc)
            raise BadInputsError(
                "Building the edited inputs took longer than %d seconds, which is what a "
                "catalog regular expression that backtracks badly looks like. Run it again "
                "with a smaller catalog to find the entry." % timeout)
        if proc.returncode != 0 or not os.path.exists(out_path):
            raise BadInputsError("Building the edited inputs failed (exit %s)." % proc.returncode)
        with open(out_path, encoding="utf-8") as handle:
            data = json.load(handle)
    if "error" in data:
        raise BadInputsError(data["error"])
    return data["variants"]


# --------------------------------------------------------------------------
# Running your code (worker subprocess, one time limit per input)
# --------------------------------------------------------------------------

def _resolve(spec, sys_path):
    for p in reversed(sys_path or []):
        if p not in sys.path:
            sys.path.insert(0, p)
    module, _, attr = spec.rpartition(":")
    if not module or not attr:
        raise ValueError("%r must look like MODULE:FUNCTION" % spec)
    if module.endswith(".py") or "/" in module or "\\" in module:
        path = os.path.abspath(module)
        # A name of its own, so a file called re.py or json.py cannot replace
        # the standard module of that name for everything that follows.
        name = "_qikly_target_" + os.path.splitext(os.path.basename(path))[0]
        sys.path.insert(0, os.path.dirname(path))
        found = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(found)
        sys.modules[name] = mod
        found.loader.exec_module(mod)
    else:
        mod = importlib.import_module(module)
    obj = mod
    for part in attr.split("."):
        obj = getattr(obj, part)
    return obj


def _under(path, folder):
    """Whether `path` is `folder` or inside it, by real path and platform case rules."""
    a = os.path.normcase(os.path.realpath(path))
    b = os.path.normcase(os.path.realpath(folder))
    return a == b or a.startswith(b.rstrip("/\\") + os.sep)


def _unwrap(func):
    """The function under any partial, bound method or decorator that records what it wraps."""
    for _ in range(20):
        if isinstance(func, functools.partial):
            func = func.func
            continue
        func = getattr(func, "__func__", func)
        wrapped = getattr(func, "__wrapped__", None)
        if wrapped is None or wrapped is func:
            break
        func = wrapped
    return func


def _origin(func):
    """The file the target's code came from, or None when it cannot be told."""
    func = _unwrap(func)
    module = sys.modules.get(getattr(func, "__module__", None) or "")
    where = getattr(module, "__file__", None)
    if where:
        return where
    code = getattr(func, "__code__", None)
    return code.co_filename if code is not None else None


def _is_environment(path):
    """Whether `path` belongs to the Python environment itself, such as a virtual environment kept in the repository."""
    parts = set(os.path.realpath(path).replace("\\", "/").split("/"))
    if parts & {"site-packages", "dist-packages"}:
        return True
    return any(_under(path, p) for p in {sys.prefix, sys.base_prefix})


def _check_origin(func, expect):
    """
    Why the target did not come from where this run says it must, or None.
    `expect` is {"under": the folder the target must be loaded from, "forbid":
    folders no loaded module may come from}. A target that imports a sibling
    from the other tree would otherwise pass for the tree it was meant to be.
    """
    origin = _origin(func)
    if not origin:
        return "qikly cannot tell which file the target was loaded from, so it cannot check it."
    if not _under(origin, expect["under"]):
        return ("the target was loaded from %s, which is not inside %s. A copy of the package installed "
                "elsewhere may be answering instead of this tree." % (origin, expect["under"]))
    for name, module in list(sys.modules.items()):
        if name == "__main__":
            continue
        where = getattr(module, "__file__", None)
        if (where and not _is_environment(where) and not _under(where, expect["under"])
                and any(_under(where, f) for f in expect.get("forbid", []))):
            return ("%s was loaded from %s, which belongs to the other tree, so this run would mix the two."
                    % (name, where))
    return None


def _work_main(spec_path, variants_path, start):
    with open(spec_path, encoding="utf-8") as handle:
        spec = json.load(handle)
    with open(variants_path, encoding="utf-8") as handle:
        texts = json.load(handle)
    # The results go out on a private copy of fd 1, and fds 1 and 2 then point
    # at the null device. Swapping sys.stdout is not enough: a C library, a
    # child process or os.write(1, ...) would write into the result stream and
    # turn true results into crashes. This runs before the target is imported,
    # so output at import time is covered too.
    real_out = os.fdopen(os.dup(1), "w", encoding="utf-8")
    null_fd = os.open(os.devnull, os.O_RDWR)
    os.dup2(null_fd, 1)
    os.dup2(null_fd, 2)
    sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")

    def say(obj):
        real_out.write(json.dumps(obj) + "\n")
        real_out.flush()

    what, name = "target", spec["target"]
    try:
        func = _resolve(spec["target"], spec.get("sys_path"))
        after = spec.get("after")
        hook = None
        if after and not after.startswith("."):
            what, name = "after hook", after
            hook = _resolve(after, spec.get("sys_path"))
    except BaseException as exc:
        say({"fatal": "%s: %s" % (type(exc).__name__, exc), "what": what, "name": name})
        return 3
    expect = spec.get("expect")
    if expect:
        problem = _check_origin(func, expect)
        if problem:
            say({"fatal": problem, "what": "origin check", "name": spec["target"]})
            return 3
    say({"ready": 1, "origin": _origin(func)})
    names = set(spec.get("reject") or ["ValueError"])
    for i in range(start, len(texts)):
        raised = None
        try:
            result = func(texts[i])
            if after:
                result = getattr(result, after[1:])() if after.startswith(".") else hook(result)
            status = "accepted"
        except (Exception, SystemExit) as exc:
            raised = type(exc).__name__
            status = "rejected" if any(c.__name__ in names for c in type(exc).__mro__) else "other_error"
        if expect and (i == start or i == len(texts) - 1):
            # Imports a target makes lazily happen on a call, so look again after the first one and
            # before the last result goes out.
            problem = _check_origin(func, expect)
            if problem:
                say({"fatal": problem, "what": "origin check", "name": spec["target"]})
                return 3
        say({"i": i, "r": status, "x": raised} if raised else {"i": i, "r": status})
    return 0


def _start(argv, cwd=None):
    kwargs = dict(stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=cwd)
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    return subprocess.Popen(argv, **kwargs)


def _kill_tree(proc):
    """Kill the process and everything it started. A plain kill leaves grandchildren alive on Windows."""
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True, timeout=30)
        else:
            import signal
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:
        pass
    try:
        proc.kill()
    except Exception:
        pass
    try:
        proc.wait(timeout=10)
    except Exception:
        pass


def run_pass(spec, texts, python=None, timeout=DEFAULT_TIMEOUT, on_result=None, progress=None,
             detail=None, info=None):
    """
    One status per input: accepted, rejected, other_error, crashed, timeout or
    not_run. A hang or a crash is charged to the input that caused it and the
    worker is started again at the next one. After MAX_WORKER_RESTARTS of them
    the rest are not_run and the second value is True.

    The worker says "ready" once the target is imported. Loading gets
    FIRST_RESULT_GRACE seconds and every input gets `timeout`, so how long an
    import takes never changes what an input is charged. The worker runs in an
    empty temporary folder, and is killed however this function ends.

    `detail`, if given, is a dict that receives {input number: exception class
    name} for the inputs that raised, and `info` a dict that receives the file
    the target was loaded from as "origin".
    """
    statuses = [None] * len(texts)
    aborted = False
    with tempfile.TemporaryDirectory(prefix="qikly-bad-run-") as tmp:
        spec_path, var_path = os.path.join(tmp, "spec.json"), os.path.join(tmp, "variants.json")
        workdir = os.path.join(tmp, "cwd")
        os.mkdir(workdir)
        with open(spec_path, "w", encoding="utf-8") as handle:
            json.dump(spec, handle)
        with open(var_path, "w", encoding="utf-8") as handle:
            json.dump(texts, handle)
        i, restarts = 0, 0
        while i < len(texts):
            proc = _start([python or sys.executable, "-I", "-B", os.path.abspath(__file__),
                           "work", spec_path, var_path, str(i)], cwd=workdir)
            lines = queue.Queue()

            def pump(stream=proc.stdout, sink=lines):
                for raw in iter(stream.readline, b""):
                    sink.put(raw)
                sink.put(None)

            threading.Thread(target=pump, daemon=True).start()
            ready, problem, budget = False, None, FIRST_RESULT_GRACE
            try:
                while i < len(texts):
                    try:
                        raw = lines.get(timeout=budget)
                    except queue.Empty:
                        if not ready:
                            raise BadInputsError("%s took longer than %d seconds to load."
                                                 % (spec["target"], FIRST_RESULT_GRACE))
                        problem = "timeout"
                        break
                    if raw is None:
                        if not ready:
                            raise BadInputsError("The worker exited while loading %s." % spec["target"])
                        problem = "crashed"
                        break
                    try:
                        msg = json.loads(raw.decode("utf-8", "replace"))
                    except ValueError:
                        continue
                    if not isinstance(msg, dict):
                        continue
                    if "fatal" in msg:
                        if msg.get("what") == "origin check":
                            raise BadInputsError("The code under test is not the code this run says it is: %s "
                                                 "Put the code on PYTHONPATH (PYTHONPATH=src for a src layout), or "
                                                 "name the target as FILE.py:FUNCTION so it loads from the tree "
                                                 "under test." % msg["fatal"])
                        raise BadInputsError("Could not load the %s %s: %s" % (msg.get("what", "target"),
                                                         msg.get("name", spec["target"]), msg["fatal"]))
                    if msg.get("ready"):
                        ready, budget = True, timeout
                        if info is not None:
                            info["origin"] = msg.get("origin")
                        continue
                    if "i" not in msg:
                        continue
                    statuses[msg["i"]] = msg["r"]
                    if detail is not None and msg.get("x"):
                        detail[msg["i"]] = msg["x"]
                    if on_result:
                        on_result(msg["i"], msg["r"])
                    i = msg["i"] + 1
                    budget = timeout
                    if progress and i % 2000 == 0:
                        progress(i, len(texts))
            finally:
                _kill_tree(proc)
            if i >= len(texts):
                break
            statuses[i] = problem
            if on_result:
                on_result(i, problem)
            i += 1
            restarts += 1
            if restarts >= MAX_WORKER_RESTARTS and i < len(texts):
                aborted = True
                break
    statuses = [s or "not_run" for s in statuses]
    return statuses, aborted


# --------------------------------------------------------------------------
# Putting it together
# --------------------------------------------------------------------------

def read_seeds(path):
    """One seed per file in a folder (sorted, not recursive), or the one file itself. UTF-8 only."""
    if os.path.isdir(path):
        files = sorted(os.path.join(path, n) for n in os.listdir(path)
                       if os.path.isfile(os.path.join(path, n)))
    elif os.path.isfile(path):
        files = [path]
    else:
        raise BadInputsError("Seeds not found: %s" % path)
    if not files:
        raise BadInputsError("No seed files in %s" % path)
    if len(files) > 200:
        raise BadInputsError("%d seed files in %s: at most 200, so the run stays readable." % (len(files), path))
    seeds = []
    for file in files:
        with open(file, "rb") as handle:
            raw = handle.read(MAX_SEED_BYTES + 1)
        if len(raw) > MAX_SEED_BYTES:
            raise BadInputsError("%s is larger than %d KB. Use a smaller sample: every edited input "
                                 "is a full copy of the seed." % (file, MAX_SEED_BYTES // 1024))
        try:
            seeds.append(raw.decode("utf-8-sig"))
        except UnicodeDecodeError:
            raise BadInputsError("%s is not UTF-8 text." % file)
    return seeds


# --------------------------------------------------------------------------
# Comparing with the code as it was at a base: `against=REF`
# --------------------------------------------------------------------------

CLEAN = ("accepted", "rejected", "other_error")
DEPENDENCY_FILES = ("*requirements*.txt", "*pyproject.toml", "*setup.cfg", "*setup.py", "*poetry.lock",
                    "*uv.lock", "*Pipfile", "*Pipfile.lock")


def _remap_dir(path, root, tree, outside=None):
    """`path` moved from the repository into the copy of the base, or unchanged when it is elsewhere."""
    if _under(path, root):
        return os.path.join(tree, os.path.relpath(os.path.realpath(path), os.path.realpath(root)))
    if outside is not None and path not in outside:
        outside.append(path)
    return path


def _remap_word(word, root, tree, outside):
    """A MODULE:FUNCTION or FILE.py:FUNCTION word, with a file path moved into the base copy."""
    if not word or not _looks_like_path(word):
        return word
    head, _, attr = word.rpartition(":")
    return _remap_dir(head, root, tree, outside) + ":" + attr


def _verdict_differences(now, base):
    """(inputs whose verdicts differ and both ran cleanly, inputs where either run did not)."""
    differ, unsure = [], []
    for k, (a, b) in enumerate(zip(now, base)):
        if a == b:
            continue
        (differ if a in CLEAN and b in CLEAN else unsure).append(k)
    return differ, unsure


def _against_passes(spec, texts, against, where, python, timeout, writer, progress):
    """
    The target's statuses on the working tree and on the code at the point the
    branch left `against`, and what differs. Returns (statuses, aborted,
    comparison, exception names). Both runs must really import their own tree:
    each worker checks the file the target came from and that nothing was loaded
    from the other tree. Whatever goes wrong on the base side is reported in the
    comparison; the working-tree results are never lost to it.
    """
    from qikly import changed_lines as cl

    places = list(where) if isinstance(where, (list, tuple)) else [where or os.getcwd()]
    found, first_error = None, None
    for place in places:
        try:
            found = cl.merge_base(against, place, flag="against", example="against=origin/main")
            break
        except cl.ChangedLinesError as exc:
            first_error = first_error or exc
    if not found:
        raise BadInputsError(str(first_error))
    root, sha = found
    comparison = {"ref": against, "base": sha, "status": None, "message": None}
    with tempfile.TemporaryDirectory(prefix="qikly-against-", ignore_cleanup_errors=True) as tmp:
        tree = os.path.join(tmp, "base")
        now_spec = dict(spec, expect={"under": root, "forbid": [tree]})
        info, now_detail = {}, {}
        statuses, aborted = run_pass(now_spec, texts, python, timeout, writer("target"),
                                     (lambda d, n: progress("target", d, n)) if progress else None,
                                     detail=now_detail, info=info)
        origin = info.get("origin")
        if not origin:
            comparison.update(status="error", message="qikly could not tell which file the target was loaded "
                              "from, so there is nothing to compare.")
            return statuses, aborted, comparison, now_detail
        rel = os.path.relpath(os.path.realpath(origin), os.path.realpath(root)).replace(os.sep, "/")
        if cl._git(root, "cat-file", "-e", "%s:%s" % (sha, rel), flag="against")[0]:
            comparison.update(status="new_file", message="%s is not in %s, so it is new in this change and there "
                              "is nothing to compare." % (rel, against))
            return statuses, aborted, comparison, now_detail
        try:
            cl.export_tree(root, sha, tree)
        except cl.ChangedLinesError as exc:
            comparison.update(status="error", message="The code at %s could not be unpacked: %s" % (against, exc))
            return statuses, aborted, comparison, now_detail

        outside = []
        base_spec = dict(spec)
        base_spec["target"] = _remap_word(spec["target"], root, tree, outside)
        after = spec.get("after")
        base_spec["after"] = _remap_word(after, root, tree, outside) if after and not after.startswith(".") else after
        base_spec["sys_path"] = [_remap_dir(p, root, tree, outside) for p in spec.get("sys_path") or []]
        base_spec["expect"] = {"under": tree, "forbid": [root]}
        base_detail = {}
        try:
            base_statuses, base_aborted = run_pass(
                base_spec, texts, python, timeout, writer("base"),
                (lambda d, n: progress("base", d, n)) if progress else None, detail=base_detail)
        except BadInputsError as exc:
            text = str(exc)
            hint = (" If the function is new in this change, there is nothing to compare." if "AttributeError" in text
                    and "not the code this run says" not in text else "")
            comparison.update(status="error", message="The code could not be run as it was at %s: %s%s"
                              % (against, text, hint))
            return statuses, aborted, comparison, now_detail

        differ, unsure = _verdict_differences(statuses, base_statuses)
        kept = differ
        if differ:
            # A difference that does not come back on a second run is noise, not a change.
            subset = [texts[k] for k in differ]
            try:
                again_now, _ = run_pass(now_spec, subset, python, timeout)
                again_base, _ = run_pass(base_spec, subset, python, timeout)
            except BadInputsError as exc:
                comparison.update(status="error", message="The second run, which checks that a difference "
                                  "repeats, failed: %s" % exc)
                return statuses, aborted or base_aborted, comparison, now_detail
            kept = [k for j, k in enumerate(differ)
                    if again_now[j] == statuses[k] and again_base[j] == base_statuses[k]]
        code, out, _ = cl._git(root, "diff", "--name-only", sha, "--", *DEPENDENCY_FILES, flag="against")
        comparison.update(status="compared", base_status=base_statuses, base_detail=base_detail,
                          differing=kept, unstable=len(differ) - len(kept), unsure=unsure, outside=outside,
                          dependency_files=[n for n in out.split("\n") if n.strip()] if not code else [])
        return statuses, aborted or base_aborted, comparison, now_detail


def run_bad_inputs(target, seeds, items, reject=("ValueError",), after=None, reference=None,
                   timeout=DEFAULT_TIMEOUT, python=None, sys_path=None, out_dir=None, progress=None,
                   against=None, where=None):
    """
    Build the edited inputs, run the target (and the reference, if any) on each,
    and return everything the report needs. `out_dir` receives results.jsonl,
    which is appended to as results arrive.
    """
    check_catalog(items)
    if not seeds:
        raise BadInputsError("No seeds.")
    if against and reference:
        raise BadInputsError("against and reference cannot be used together yet. Give one of them.")
    # The build always runs on qikly's own interpreter (it is qikly's code);
    # `python` chooses only the interpreter that runs your target.
    variants = build_in_subprocess(seeds, items, python=None)
    # The worker runs isolated, which drops PYTHONPATH, so the user's own
    # entries are passed in by hand.
    extra = [os.path.abspath(p) for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p]
    sys_path = list(sys_path or []) + [p for p in extra if p not in (sys_path or [])]
    if not out_dir:
        parent = os.path.join(tempfile.gettempdir(), "qikly-bad-inputs")
        os.makedirs(parent, exist_ok=True)
        out_dir = tempfile.mkdtemp(prefix=datetime.now().strftime("%Y%m%d-%H%M%S-"), dir=parent)
    os.makedirs(out_dir, exist_ok=True)
    results_path = os.path.join(out_dir, "results.jsonl")
    texts = [v["text"] for v in variants]
    with open(results_path, "w", encoding="utf-8") as sink:
        for v in variants:
            sink.write(json.dumps({"variant": v["id"], "seed": v["seed"], "text": v["text"],
                                   "entries": [items[e]["name"] for e in v["entries"]]}) + "\n")

        def writer(label):
            def write(i, status):
                sink.write(json.dumps({"pass": label, "i": i, "status": status}) + "\n")
                sink.flush()
            return write

        spec = {"target": target, "after": after, "reject": list(reject), "sys_path": sys_path or []}
        comparison, t_detail = None, {}
        if against:
            t_status, aborted, comparison, t_detail = _against_passes(spec, texts, against, where, python,
                                                                       timeout, writer, progress)
        else:
            t_status, aborted = run_pass(spec, texts, python, timeout, writer("target"),
                                         (lambda d, n: progress("target", d, n)) if progress else None)
        r_status, r_aborted = None, False
        if reference:
            rspec = {"target": reference, "after": None, "reject": list(reject), "sys_path": sys_path or []}
            r_status, r_aborted = run_pass(rspec, texts, python, timeout, writer("reference"),
                                           (lambda d, n: progress("reference", d, n)) if progress else None)
    return {"target": target, "reference": reference, "seeds": len(seeds), "seed_texts": seeds, "items": items,
            "variants": variants, "target_status": t_status, "reference_status": r_status,
            "aborted": aborted or r_aborted, "out_dir": out_dir, "results_path": results_path,
            "against": comparison, "target_detail": t_detail}


def _show_edit(seed, edited, radius=30):
    """
    A window of the edited input around the first character that differs from
    its seed, so the edit is the thing you see. Cutting from the start showed
    the unedited beginning of a long seed and hid every edit made late in it.
    """
    at = 0
    limit = min(len(seed), len(edited))
    while at < limit and seed[at] == edited[at]:
        at += 1
    start, end = max(0, at - radius), min(len(edited), at + radius)
    shown = repr(edited[start:end])
    return ("..." if start > 0 else "") + shown + ("..." if end < len(edited) else "")


def format_report(result, examples=EXAMPLES_PER_FAMILY):
    """The text report. It never calls anything a bug."""
    items, variants = result["items"], result["variants"]
    t, r = result["target_status"], result["reference_status"]
    counts = {}
    for s in t:
        counts[s] = counts.get(s, 0) + 1
    out = []
    out.append("qikly --bad-inputs: %s on %d seed(s), %d distinct edited inputs"
               % (result["target"], result["seeds"], len(variants)))
    out.append("  accepted %d | rejected %d | other error %d | crashed %d | timeout %d | not run %d" % (
        counts.get("accepted", 0), counts.get("rejected", 0), counts.get("other_error", 0),
        counts.get("crashed", 0), counts.get("timeout", 0), counts.get("not_run", 0)))
    if result["aborted"]:
        out.append("  Stopped early: too many hangs or crashes. The inputs after the stop were not run.")
    lenient = (len(variants) >= ACCEPTS_ALMOST_ALL_MIN_VARIANTS
               and counts.get("accepted", 0) >= ACCEPTS_ALMOST_ALL * len(variants))
    if lenient:
        out.append("Your code accepted nearly every edited input (%d of %d). If it is meant to reject bad "
                   "input, it may signal that by returning a value instead of raising, which needs a small "
                   "wrapper that raises an exception, or it may not check its input at all."
                   % (counts.get("accepted", 0), len(variants)))
    out.append("")

    def families(indices):
        fam = {}
        for k in indices:
            for e in variants[k]["entries"]:
                fam.setdefault(e, []).append(k)
        return sorted(fam.items(), key=lambda kv: (-len(kv[1]), items[kv[0]]["name"]))

    def more_line(listed):
        if len(listed) > MAX_FAMILIES_SHOWN:
            out.append("  ... and %d more families (every edited input is in the results file below)"
                       % (len(listed) - MAX_FAMILIES_SHOWN))

    compared = bool(result.get("against") and result["against"]["status"] == "compared")
    if compared:
        out.append("Showing only what changed against %s. Every edited input the code accepted, one by one, "
                   "is in the results file below." % result["against"]["ref"])
    elif r is None:
        out.append("No reference was given, so nothing below is called a bug. Accepting an edited "
                   "input is only a problem when a rule says it must be rejected, and a lenient but "
                   "correct implementation accepts many of them."
                   + ("" if lenient else " Read the families, not the counts."))
        accepted = [k for k, s in enumerate(t) if s == "accepted"]
        out.append("")
        listed = sorted(families(accepted), key=lambda kv: items[kv[0]].get("expected") != "reject")
        if lenient:
            flagged = [kv for kv in listed if items[kv[0]].get("expected") == "reject"]
            out.append("The list of accepted edits by family is left out: it would repeat almost every edit."
                       + (" Families the catalog marks reject are listed below." if flagged else ""))
            listed = flagged
        else:
            out.append("Accepted edited inputs by family (an input can belong to several):")
            if not accepted:
                out.append("  none")
        if not lenient or listed:
            for e, ks in listed[:MAX_FAMILIES_SHOWN]:
                note = "  [catalog says reject]" if items[e].get("expected") == "reject" else ""
                out.append("  %s: %d%s" % (items[e]["name"], len(ks), note))
                for k in ks[:examples]:
                    out.append("      %s" % _show_edit(result["seed_texts"][variants[k]["seed"]],
                                                        variants[k]["text"]))
            more_line(listed)
    else:
        refused = [k for k, s in enumerate(r) if s == "rejected"]
        candidates = [k for k in refused if t[k] == "accepted"]
        rc = {}
        for st in r:
            rc[st] = rc.get(st, 0) + 1
        out.append("Reference %s: rejected %d | accepted %d | other error %d | crashed %d | timeout %d | not run %d" % (
            result["reference"], rc.get("rejected", 0), rc.get("accepted", 0), rc.get("other_error", 0),
            rc.get("crashed", 0), rc.get("timeout", 0), rc.get("not_run", 0)))
        unclean = sum(rc.get(k, 0) for k in ("other_error", "crashed", "timeout", "not_run"))
        if unclean * 2 > len(r):
            out.append("WARNING: the reference did not run cleanly on most inputs, so the list below says "
                       "little. Check the reference name and signature, and that a reference "
                       "which raises its own exception class has that name in reject=.")
        elif not refused:
            out.append("Note: the reference rejected nothing. If it should reject some of these inputs, "
                       "check that it raises the exception named in reject=.")
        out.append("%d of the inputs the reference rejects are accepted by your code." % len(candidates))
        out.append("These are candidates, not bugs: the two may follow different versions of the "
                   "rules. Check each by hand before you rely on it.")
        out.append("")
        if not candidates:
            out.append("  none")
        listed = sorted(families(candidates), key=lambda kv: items[kv[0]].get("expected") != "reject")
        for e, ks in listed[:MAX_FAMILIES_SHOWN]:
            note = "  [catalog says reject]" if items[e].get("expected") == "reject" else ""
            out.append("  %s: %d%s" % (items[e]["name"], len(ks), note))
            for k in ks[:examples]:
                out.append("      %s" % _show_edit(result["seed_texts"][variants[k]["seed"]], variants[k]["text"]))
        more_line(listed)
    a = result.get("against")
    if a:
        out.append("")
        out.append("Compared with %s, the point where your branch left it (commit %s):" % (a["ref"], a["base"][:8]))
        if a["status"] in ("new_file", "error"):
            out.append("  " + a["message"])
        else:
            base, names, now_names = a["base_status"], a["base_detail"], result.get("target_detail") or {}
            differing = a["differing"]
            out.append("  %d of %d edited inputs changed verdict." % (len(differing), len(variants)))
            if a["unstable"]:
                out.append("  %d more differed on one run and not on a repeat, so they are not counted." % a["unstable"])
            if a["unsure"]:
                out.append("  %d were a timeout, a crash or not run in one of the two runs, and are not compared."
                           % len(a["unsure"]))
            if not differing:
                ran = len(variants) - len(a["unsure"])
                if ran * 2 < len(variants):
                    out.append("  WARNING: only %d of %d edited inputs ran in both versions, so this says little "
                               "about whether they differ." % (ran, len(variants)))
                else:
                    out.append("  The %d edited inputs that ran in both versions got the same verdict, at %s and now."
                               % (ran, a["ref"]))
            else:
                widened = [k for k in differing if base[k] == "rejected" and t[k] == "accepted"]
                narrowed = [k for k in differing if base[k] == "accepted" and t[k] == "rejected"]
                other = [k for k in differing if k not in widened and k not in narrowed]
                moves = {}
                for k in differing:
                    key = (base[k], names.get(k), t[k], now_names.get(k))
                    moves[key] = moves.get(key, 0) + 1

                def label(status, exc):
                    return status.replace("_", " ") + (" (%s)" % exc if exc else "")
                for (bs, bx, ns, nx), count in sorted(moves.items(), key=lambda kv: -kv[1])[:5]:
                    out.append("  %d: %s at %s, now %s" % (count, label(bs, bx), a["ref"], label(ns, nx)))
                for title, group in (("Accepted now, rejected at %s (the change widened what the code accepts)"
                                      % a["ref"], widened),
                                     ("Rejected now, accepted at %s (the change narrowed it)" % a["ref"], narrowed),
                                     ("Other changes (an error that differs)", other)):
                    if not group:
                        continue
                    out.append("")
                    out.append("%s: %d" % (title, len(group)))
                    listed = families(group)
                    for e, ks in listed[:MAX_FAMILIES_SHOWN]:
                        out.append("  %s: %d" % (items[e]["name"], len(ks)))
                        for k in ks[:examples]:
                            out.append("      %s" % _show_edit(result["seed_texts"][variants[k]["seed"]],
                                                                variants[k]["text"]))
                    more_line(listed)
                out.append("")
                out.append("A change in what is accepted is not a bug by itself: it may be what the change is for. "
                           "Check the ones you did not intend.")
            if a["dependency_files"]:
                out.append("Dependency files changed since %s (%s). Both runs used the packages installed now, so "
                           "a difference may come from them." % (a["ref"], ", ".join(a["dependency_files"][:5])))
            if a["outside"]:
                out.append("Used as they are for both runs, because they are outside the repository: %s."
                           % ", ".join(a["outside"][:5]))
    out.append("")
    out.append("Every edited input and its result: %s" % result["results_path"])
    return "\n".join(out)


# --------------------------------------------------------------------------
# What the command line says: key=value words, or a config file
# --------------------------------------------------------------------------

SPEC_KEYS = {
    "target": "the code to test, MODULE:FUNCTION or FILE.py:FUNCTION, called with one string",
    "seeds": "valid inputs to break: one UTF-8 file, or a folder with one input per file (at most 200)",
    "reject": "comma-separated exception class names that mean rejected (default ValueError)",
    "after": "something to do with the result inside the timed call: MODULE:FUNCTION, or .method",
    "reference": "a trusted implementation of the same rules, MODULE:FUNCTION, called the same way",
    "against": "a git ref, such as origin/main or a release tag: also runs your code as it was where your branch "
               "left that ref, and lists the edited inputs whose verdict changed (not with reference)",
    "catalog": "a YAML or JSON file of extra edit families, added to the built-in ones",
    "timeout": "the time limit for one input, in whole seconds (default 5)",
    "name": "a label for the report heading (config files with several runs)",
}
SPEC_USAGE = (
    "Give key=value words, or the path of a YAML or JSON config file:\n"
    "  qikly --bad-inputs target=parser:parse seeds=samples/\n"
    "  qikly --bad-inputs target=parser:parse seeds=samples/ reference=ref:check timeout=10\n"
    "  qikly --bad-inputs target=parser:parse seeds=samples/ against=origin/main\n"
    "  qikly --bad-inputs my_check.yaml\n"
    "Keys:\n" + "".join("  %-10s %s\n" % (k, v) for k, v in SPEC_KEYS.items()) +
    "A config file holds the same keys. Several runs: put them under `runs:` as a list, with shared keys at the "
    "top. Relative paths in a config file are relative to the file; on the command line, to where you ran it.")


def _looks_like_path(value):
    head = value.rpartition(":")[0] or value
    return head.endswith(".py") or "/" in head or "\\" in head


def _resolve_run(raw, base):
    """One run from a mapping of keys: validated, typed, paths made absolute against `base`."""
    unknown = [k for k in raw if k not in SPEC_KEYS]
    if unknown:
        raise BadInputsError("Unknown key %s. Keys: %s." % (", ".join(repr(k) for k in unknown), ", ".join(SPEC_KEYS)))
    for needed in ("target", "seeds"):
        if not raw.get(needed):
            raise BadInputsError("Missing %r.\n%s" % (needed, SPEC_USAGE))
    for key in ("target", "seeds", "after", "reference", "catalog", "name", "against"):
        if raw.get(key) is not None and not isinstance(raw[key], str):
            raise BadInputsError("%s must be text, not %r." % (key, raw[key]))
    against = (raw.get("against") or "").strip() or None
    if against and raw.get("reference"):
        raise BadInputsError("against and reference cannot be used together yet. Give one of them.")

    def where(path):
        return path if os.path.isabs(path) else os.path.join(base, path)

    target = str(raw["target"])
    if _looks_like_path(target):
        head, _, attr = target.rpartition(":")
        target = where(head) + ":" + attr
    timeout = raw.get("timeout", DEFAULT_TIMEOUT)
    try:
        timeout = int(timeout)
    except (TypeError, ValueError):
        raise BadInputsError("timeout needs a whole number of seconds, 1 or more, not %r." % (timeout,))
    if timeout < 1:
        raise BadInputsError("timeout needs a whole number of seconds, 1 or more, not %d." % timeout)
    reject = raw.get("reject", "ValueError")
    if isinstance(reject, str):
        names = reject.split(",")
    elif isinstance(reject, list) and all(isinstance(n, str) for n in reject):
        names = reject
    else:
        raise BadInputsError("reject must be a comma-separated string or a list of exception class names, such as "
                             "ValueError.")
    reject = [n.strip() for n in names if n.strip()]
    if not reject:
        raise BadInputsError("reject needs at least one exception class name, such as ValueError.")
    after = raw.get("after") or None
    if after and not str(after).startswith(".") and _looks_like_path(str(after)):
        head, _, attr = str(after).rpartition(":")
        after = where(head) + ":" + attr
    reference = raw.get("reference")
    if reference and _looks_like_path(str(reference)):
        head, _, attr = str(reference).rpartition(":")
        reference = where(head) + ":" + attr
    return {"name": raw.get("name"), "target": target, "seeds": where(str(raw["seeds"])), "reject": reject,
            "after": after, "reference": reference or None, "against": against,
            "catalog": where(str(raw["catalog"])) if raw.get("catalog") else None, "timeout": timeout,
            "base": base}


def parse_spec(words, cwd):
    """
    The words after --bad-inputs, as a list of runs. One word that names a YAML or JSON file is a config file; any
    other words must each be key=value. Raises BadInputsError with the usage text when something is wrong.
    """
    words = list(words or [])
    if not words:
        raise BadInputsError(SPEC_USAGE)
    if len(words) == 1 and "=" not in words[0]:
        path = words[0] if os.path.isabs(words[0]) else os.path.join(cwd, words[0])
        if not (words[0].lower().endswith((".yaml", ".yml", ".json")) or os.path.isfile(path)):
            raise BadInputsError("Expected key=value words or the path of a config file, got %r.\n%s"
                                 % (words[0], SPEC_USAGE))
        import yaml

        try:
            with open(path, encoding="utf-8") as handle:
                data = yaml.safe_load(handle)
        except OSError as exc:
            raise BadInputsError("Cannot read the config file %s: %s" % (path, exc))
        except yaml.YAMLError as exc:
            raise BadInputsError("The config file %s is not valid YAML or JSON: %s" % (path, exc))
        if not isinstance(data, dict):
            raise BadInputsError("The config file %s must be a mapping of keys." % path)
        base = os.path.dirname(os.path.abspath(path))
        shared = {k: v for k, v in data.items() if k != "runs"}
        runs = data.get("runs")
        if runs is None:
            return [_resolve_run(shared, base)]
        if not isinstance(runs, list) or not runs or not all(isinstance(r, dict) for r in runs):
            raise BadInputsError("`runs` in %s must be a list of mappings of keys." % path)
        return [_resolve_run({**shared, **r}, base) for r in runs]
    raw = {}
    for word in words:
        key, eq, value = word.partition("=")
        if not eq or not key:
            raise BadInputsError("Expected key=value, got %r.\n%s" % (word, SPEC_USAGE))
        if key in raw:
            raise BadInputsError("The key %r is given twice." % key)
        raw[key] = value
    return [_resolve_run(raw, cwd)]


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "build":
        sys.exit(_build_main(sys.argv[2], sys.argv[3]))
    if len(sys.argv) == 5 and sys.argv[1] == "work":
        sys.exit(_work_main(sys.argv[2], sys.argv[3], int(sys.argv[4])))
    sys.exit(2)
