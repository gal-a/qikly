"""
Run mutmut next to qikly on one library from the try-it list, and make the misses of both tools
readable without knowing which tool listed which. Used by `python tools/try_library.py NAME --mutmut`.

Everything happens in the library's own folder and virtual environment, on a COPY of the project, so
the clone is never changed. mutmut is pinned, runs with at most two workers, and is stopped after a
time cap (its whole process tree). Nothing is sent anywhere by this file.
"""

import json
import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

MUTMUT_VERSION = "3.10.0"
CAP_SECONDS = 2400
WORKERS = 2
PER_TOOL = 6
SEED = 20261209
SKIP = {
    ".git",
    "mutants",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    "qikly-suite-score",
    "home",
    "tmp",
}
HERE = Path(__file__).resolve().parent


def source_path_for(module):
    """What mutmut calls the source path: `src` for a src layout, the package folder, or the file itself."""
    parts = Path(module).parts
    if parts[0] == "src":
        return "src"
    return parts[0] if len(parts) > 1 else module


def config_for(project, module, tests):
    """The mutmut settings: this one module, these tests, and everything else copied beside it."""
    source = source_path_for(module)
    also = sorted(e for e in os.listdir(project) if e not in SKIP and e != source)
    return {
        "source_paths": [source],
        "only_mutate": [module],
        "also_copy": also,
        "pytest_add_cli_args_test_selection": tests.split(),
    }


def write_config(project, module, tests):
    """Add the settings to the copy's pyproject.toml or setup.cfg. Refuses a project that already has some."""
    project = Path(project)
    cfg = config_for(project, module, tests)
    pyproject, setup_cfg = project / "pyproject.toml", project / "setup.cfg"
    if pyproject.exists():
        text = pyproject.read_text(encoding="utf-8")
        if "[tool.mutmut]" in text:
            raise ValueError("the project already has a [tool.mutmut] section")
        body = "".join(f"{k} = {json.dumps(v)}\n" for k, v in cfg.items())
        pyproject.write_text(text + "\n[tool.mutmut]\n" + body, encoding="utf-8", newline="")
    else:
        text = setup_cfg.read_text(encoding="utf-8") if setup_cfg.exists() else ""
        if "[mutmut]" in text:
            raise ValueError("the project already has a [mutmut] section")
        body = "".join(f"{k} =\n" + "".join(f"    {x}\n" for x in v) for k, v in cfg.items())
        setup_cfg.write_text(text + "\n[mutmut]\n" + body, encoding="utf-8")
    return cfg


def copy_project(clone, dest):
    shutil.copytree(clone, dest, ignore=shutil.ignore_patterns(*SKIP, "*.pyc"))


def kill_tree(process):
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True)
    else:
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            process.kill()


def run_capped(command, cap, log, cwd, env):
    """Run a command with its output in a log file; after `cap` seconds stop it and everything it started."""
    began = time.time()
    options = (
        {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
        if os.name == "nt"
        else {"start_new_session": True}
    )
    with open(log, "wb") as out:
        process = subprocess.Popen(
            [str(part) for part in command],
            cwd=cwd,
            env=env,
            stdout=out,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            **options,
        )
        try:
            code, capped = process.wait(timeout=cap), False
        except subprocess.TimeoutExpired:
            kill_tree(process)
            process.wait()
            code, capped = None, True
    return {"returncode": code, "capped": capped, "seconds": round(time.time() - began, 1)}


def tail(path, size=4000):
    try:
        return Path(path).read_bytes()[-size:].decode("utf-8", errors="replace").replace("\r", "\n")
    except OSError:
        return ""


def compare(
    clone,
    venv_python,
    mutmut_exe,
    entry,
    document,
    workdir,
    env,
    network_env,
    out_dir,
    run=subprocess.run,
    cap=CAP_SECONDS,
):
    """
    Returns a dict with the counts, the output folder and a note, or raises RuntimeError with a plain
    message. `document` is qikly's own --json result for the same module and tests.
    """
    workdir, out_dir = Path(workdir), Path(out_dir)
    module, tests = entry["module"], entry["tests"]
    install = [venv_python, "-m", "pip", "install", "--quiet", f"mutmut=={MUTMUT_VERSION}"]
    if run([str(x) for x in install], env=network_env).returncode:
        raise RuntimeError("Installing mutmut failed.")
    project = workdir / "mut"
    copy_project(clone, project)
    try:
        write_config(project, module, tests)
    except ValueError as error:
        raise RuntimeError(f"mutmut was not run: {error}.") from None
    log = workdir / "mutmut.log"
    ran = run_capped([mutmut_exe, "run", "--max-children", str(WORKERS)], cap, log, project, env)
    out_dir.mkdir(parents=True, exist_ok=True)
    survivors, counts = out_dir / "mutmut-survivors.json", out_dir / "counts-mutmut.json"
    done = run(
        [str(x) for x in (venv_python, HERE / "_mutmut_export.py", module, survivors, counts)],
        cwd=project,
        env=env,
        capture_output=True,
        text=True,
    )
    if done.returncode or not counts.exists():
        (out_dir / "mutmut-log-tail.txt").write_text(tail(log), encoding="utf-8")
        raise RuntimeError(
            "mutmut ran but its results could not be read; the end of its log is in mutmut-log-tail.txt."
        )
    summary = json.loads(counts.read_text(encoding="utf-8"))
    summary.update(ran)
    qikly_doc = out_dir / "qikly-result.json"
    qikly_doc.write_text(json.dumps(document or {}), encoding="utf-8")
    done = run(
        [
            str(x)
            for x in (
                venv_python,
                HERE / "_blind_items.py",
                Path(clone) / module,
                entry["name"],
                qikly_doc,
                survivors,
                out_dir,
                SEED,
                PER_TOOL,
            )
        ],
        env=env,
        capture_output=True,
        text=True,
    )
    if done.returncode:
        (out_dir / "mutmut-log-tail.txt").write_text(tail(log), encoding="utf-8")
        raise RuntimeError("The items to read could not be built: " + (done.stderr or "")[-300:])
    sizes = json.loads((done.stdout or "{}").strip().splitlines()[-1])
    if not summary.get("tested"):
        (out_dir / "mutmut-log-tail.txt").write_text(tail(log), encoding="utf-8")
    for transient in (survivors, qikly_doc):
        transient.unlink(missing_ok=True)
    return {"summary": summary, "sizes": sizes, "out_dir": str(out_dir)}


def describe(result, document):
    """The lines to paste into a Usage report, before the contributor reads the items."""
    s = result["summary"]
    lines = []
    if document and document.get("status") == "scored":
        lines.append(
            f"qikly: {document['planted']} faults planted, {document['caught']} caught, {document['missed']} missed."
        )
    if s.get("tested"):
        status = " Stopped at the time cap." if s.get("capped") else ""
        lines.append(
            f"mutmut {MUTMUT_VERSION}: {s['generated']} mutants made, {s['tested']} tested, {s['killed']} killed, "
            f"{s['survived']} survived ({s['timeout']} timed out, {s['no_tests']} with no test), in {s['seconds']:.0f} seconds.{status}"
        )
    else:
        lines.append(
            f"mutmut {MUTMUT_VERSION}: tested no mutants; see mutmut-log-tail.txt in {result['out_dir']}."
        )
    sizes = result["sizes"]["drawn_and_pool"]
    lines.append(
        f"Items to read: up to {PER_TOOL} from each tool, drawn from {sizes['qikly'][1]} and {sizes['mutmut'][1]}."
    )
    left_out = sizes.get("qikly_ambiguous_left_out")
    if left_out:
        lines.append(
            f"{left_out} qikly miss(es) were left out of the items: their line has two places with the same "
            "description, so which one was missed is not known."
        )
    return lines
