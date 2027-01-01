"""Build --extra-faults records from eligible single-line calls in a static audit.

Export only proposes changes. Scoring runs project code with your permissions.
Relative paths use the working directory at the call and network clients may
still contact configured proxies.
"""

import ast
import sys

# Position, parameter name and replacement. Method positions exclude self.
SWAPS = {
    "importlib.import_module": (0, "name", '"qikly_fault_mod"'),
    "importlib.util.spec_from_file_location": (1, "location", '"qikly_missing.py"'),
    "pathlib.Path.write_text": (0, "data", '"qikly_fault_ran = True\\n"'),
    "pathlib.Path.write_bytes": (0, "data", 'b"qikly_fault_ran = True\\n"'),
    "zipfile.ZipFile.extract": (1, "path", '"qikly_fault"'),
    "zipfile.ZipFile.extractall": (0, "path", '"qikly_fault"'),
    "tarfile.TarFile.extract": (1, "path", '"qikly_fault"'),
    "tarfile.TarFile.extractall": (0, "path", '"qikly_fault"'),
    "shutil.unpack_archive": (0, "filename", '"qikly_fault.zip"'),
    "urllib.request.urlopen": (0, "url", '"https://qikly-fault.invalid"'),
    "urllib.request.urlretrieve": (0, "url", '"https://qikly-fault.invalid"'),
    "requests.get": (0, "url", '"https://qikly-fault.invalid"'),
    "requests.post": (0, "url", '"https://qikly-fault.invalid"'),
    "requests.request": (1, "url", '"https://qikly-fault.invalid"'),
    "httpx.get": (0, "url", '"https://qikly-fault.invalid"'),
    "httpx.post": (0, "url", '"https://qikly-fault.invalid"'),
}


def fault_for_call(source, relative, node, call):
    """Only replace a named value when the call and its argument are unambiguous."""
    if call not in SWAPS or node.lineno != node.end_lineno:
        return None
    index, parameter, literal = SWAPS[call]
    if call.startswith(("zipfile.ZipFile.", "tarfile.TarFile.", "pathlib.Path.")):
        # Class.method(instance, ...) has an explicit receiver.
        if not isinstance(node.func, ast.Attribute):
            return None
        if not isinstance(node.func.value, ast.Call):
            index += 1
    arg = next((kw.value for kw in node.keywords if kw.arg == parameter), None)
    if arg is None:
        if len(node.args) <= index or any(isinstance(a, ast.Starred) for a in node.args[:index]):
            return None
        arg = node.args[index]
    if not isinstance(arg, ast.Name):
        return None

    # AST column offsets count UTF-8 bytes, including any non-ASCII prefix.
    line = source.encode("utf-8").split(b"\n")[node.lineno - 1]
    original = line[node.col_offset : node.end_col_offset].decode("utf-8")
    if source.count(original) != 1:
        print(
            f"skipped {relative}:{node.lineno}: the call text is not unique in its file",
            file=sys.stderr,
        )
        return None
    replacement = (
        line[node.col_offset : arg.col_offset]
        + literal.encode("utf-8")
        + line[arg.end_col_offset : node.end_col_offset]
    ).decode("utf-8")
    return {
        "file": relative,
        "original": original,
        "replacement": replacement,
        "why": f"{call} at {relative}:{node.lineno} replaces {parameter} with {literal}.",
    }
