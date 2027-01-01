"""Review a pytest file statically or collect explicitly requested case IDs."""

import ast
from collections import Counter
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tokenize

from qikly.agent_tools.vacuous_tests import REFUSAL
from qikly.orchestrator.orchestrator import _validate_generated_tests

COLLECTION_TIMEOUT = 30


def _names_read(node: ast.AST) -> set[str]:
    return {
        name.id
        for name in ast.walk(node)
        if isinstance(name, ast.Name) and isinstance(name.ctx, ast.Load)
    }


def _uses_case_in_call(
    expression: ast.AST, inputs: set[str], functions: set[str], modules: set[str]
) -> bool:
    for node in ast.walk(expression):
        if not isinstance(node, ast.Call):
            continue
        match node.func:
            case ast.Name(id=name) if name in functions:
                pass
            case ast.Attribute(value=ast.Name(id=name)) if name in modules:
                pass
            case _:
                continue
        if any(
            _names_read(arg) & inputs for arg in [*node.args, *(kw.value for kw in node.keywords)]
        ):
            return True
    return False


def _looped_cases(test: ast.FunctionDef, functions: set[str], modules: set[str]) -> int | None:
    # shortcut: only a final straight-line loop with literal setup, widen when other shapes have reviewed examples.
    body = test.body[1:] if ast.get_docstring(test, clean=False) is not None else test.body
    if not body or not isinstance(loop := body[-1], ast.For) or loop.orelse:
        return None
    if not isinstance(loop.iter, (ast.List, ast.Tuple)) or len(loop.iter.elts) < 2:
        return None
    if any(isinstance(item, ast.Starred) for item in loop.iter.elts):
        return None
    if len({ast.dump(item) for item in loop.iter.elts}) < 2:
        return None
    if not all(
        isinstance(node, (ast.Name, ast.List, ast.Tuple, ast.Store))
        for node in ast.walk(loop.target)
    ):
        return None
    inputs = {node.id for node in ast.walk(loop.target) if isinstance(node, ast.Name)}
    protected = inputs.copy()
    for statement in body[:-1]:
        match statement:
            case ast.Assign(targets=[ast.Name(id=name)], value=ast.Constant()):
                protected.add(name)
            case _:
                return None
    results: set[str] = set()
    checked = False
    for statement in loop.body:
        match statement:
            case ast.Assign(targets=[ast.Name(id=name)], value=value) if name not in protected:
                read = _names_read(value)
                depends_on_case = bool(read & inputs)
                from_operation = bool(read & results) or _uses_case_in_call(
                    value, inputs, functions, modules
                )
                inputs.discard(name)
                results.discard(name)
                if depends_on_case:
                    inputs.add(name)
                if from_operation:
                    results.add(name)
            case ast.Assert(test=condition):
                checked |= bool(_names_read(condition) & results) or _uses_case_in_call(
                    condition, inputs, functions, modules
                )
            case ast.With(
                items=[
                    ast.withitem(
                        context_expr=ast.Call(
                            func=ast.Attribute(value=ast.Name(id="pytest"), attr="raises")
                        )
                    )
                ],
                body=[ast.Expr(value=ast.Call() as call)],
            ):
                checked |= _uses_case_in_call(call, inputs, functions, modules)
            case _:
                return None
    return loop.lineno if checked else None


def _case_hints(source: str) -> list[tuple[int, str]]:
    tree = ast.parse(source)
    functions = {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}
    functions.update(
        alias.asname or alias.name
        for node in tree.body
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    )
    modules = {
        alias.asname or alias.name.split(".")[0]
        for node in tree.body
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    hints = []
    defined: set[str] = set()
    for node in reversed(tree.body):
        if not isinstance(node, ast.FunctionDef) or not node.name.startswith("test_"):
            continue
        if node.name in defined:
            hints.append((node.lineno, "shadowed-test-definition"))
            continue
        defined.add(node.name)
        if (line := _looped_cases(node, functions, modules)) is not None:
            hints.append((line, "looped-test-cases"))
    return sorted(hints)


def _hints(path, folder):
    ty = shutil.which("ty")
    if not ty:
        return None
    try:
        run = subprocess.run(
            [ty, "check", "--output-format", "gitlab", "--python", sys.executable, str(path)],
            cwd=folder,
            capture_output=True,
            encoding="utf-8",
            timeout=30,
        )
        if run.returncode not in (0, 1):
            return None
        # Diagnostic messages can quote unreviewed source and literal values.
        # Keep just the rule and position in this draft.
        messages = json.loads(run.stdout)
        if not isinstance(messages, list) or (run.returncode and not messages):
            return None
        hints = set()
        for message in messages:
            rule = message["check_name"]
            location = message["location"]
            if (Path(folder) / location["path"]).resolve() != path.resolve():
                continue
            line = int(location["positions"]["begin"]["line"])
            if re.fullmatch("[a-z0-9-]+", rule):
                hints.add((line, rule))
        return sorted(
            hints, key=lambda h: (h[1] != "missing-attribute", h[1] == "unresolved-import", h)
        )
    except (subprocess.TimeoutExpired, OSError, ValueError, KeyError, TypeError):
        return None


def _check_cases(path, words, folder):
    from qikly.compare_checkouts import collect_cases

    if path.suffix != ".py" or "::" in str(path):
        print("Use case=ID only with a reviewed .py file.", file=sys.stderr)
        return 2
    cases = set()
    plugins = []
    for word in words:
        key, sep, case = word.partition("=")
        if key == "plugins" and sep and not plugins:
            plugins = [name.strip() for name in case.split(",")]
            continue
        if key != "case" or not sep or not case.strip() or case in cases:
            print("Give each expected pytest case once as case=ID.", file=sys.stderr)
            return 2
        cases.add(case)
    if not cases:
        print("Give at least one case=ID to collect cases.", file=sys.stderr)
        return 2
    try:
        result = collect_cases(path, folder, COLLECTION_TIMEOUT, plugins)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    if "error" in result:
        print(json.dumps(result, indent=2))
        return 1
    counts = Counter(result["collected"])
    result["missing"] = sorted(cases - counts.keys())
    result["extra"] = sorted(counts.keys() - cases)
    result["duplicates"] = sorted(case for case, count in counts.items() if count > 1)
    print(json.dumps(result, indent=2))
    return int(bool(result["missing"] or result["extra"] or result["duplicates"]))


def check(filename, folder, words=()):
    path = Path(folder) / filename
    if not path.is_file() or not path.name.endswith((".py", ".py.txt")):
        print(
            "Give --check-tests one existing .py or .py.txt file. "
            "A replay config must end in .yaml, .yml or .json.",
            file=sys.stderr,
        )
        return 2
    if words:
        return _check_cases(path, words, folder)
    try:
        with tokenize.open(path) as handle:
            source = handle.read()
            reason = _validate_generated_tests(source, "draft")
    except (OSError, SyntaxError, UnicodeError, LookupError):
        print("Cannot read the test file as Python source.", file=sys.stderr)
        return 2
    if reason:
        # The retry prompt quotes the assertion, which can contain fixture data.
        print(reason.partition(":")[0] if REFUSAL in reason else reason, file=sys.stderr)
        return 1
    print("Qikly's generated-test checks passed. No tests ran.")
    try:
        case_hints = _case_hints(source)
    except RecursionError:
        case_hints = []
    if case_hints:
        print("Advisory test case hints.")
    for line, rule in case_hints[:10]:
        advice = (
            "A later module-level definition uses the same test name."
            if rule == "shadowed-test-definition"
            else "If each example starts fresh, use separate pytest cases so one failure cannot hide another."
        )
        print(f"  line {line}  {rule}  {advice}")
    if len(case_hints) > 10:
        print(f"  {len(case_hints) - 10} more.")
    hints = _hints(path, folder)
    if hints is None:
        print("ty unavailable. To get optional type hints, check that ty runs in this project.")
    elif hints:
        print("Advisory ty findings. Verify the API and import paths in the test environment.")
        for line, rule in hints[:10]:
            print(f"  line {line}  {rule}")
        if len(hints) > 10:
            print(f"  {len(hints) - 10} more. Run ty check on the file for details.")
    else:
        print("ty reported no findings in the test file.")
    print(
        "For an ambiguous rejection, run a valid control, then change only the trigger "
        "and check the specific outcome."
    )
    return 0
