"""
Run INSIDE the library's virtual environment (qikly and the library's source are read, never imported):

    python tools/_blind_items.py SOURCE_FILE MODULE_NAME QIKLY_DOC.json SURVIVORS.json OUT_DIR SEED PER

Draws up to PER misses of qikly (from its --json document) and up to PER surviving mutants of mutmut,
rewrites both through ast.unparse so they look alike, merges identical changes, shuffles them, and
writes OUT_DIR/items.md (no tool named) and OUT_DIR/key.json (which tool listed which item).
"""

import ast
import difflib
import json
import random
import sys
from pathlib import Path

from qikly import mutation as qm

FAMILIES = tuple(qm.FAMILIES) + tuple(getattr(qm, "EXTRA_FAMILIES", ()))
MAX_LINES = 12


def shown(src, mutated):
    """(before, after, context, first line) of the changed region, or None."""
    a = ast.unparse(ast.parse(src)).split("\n")
    b = mutated.split("\n")
    ops = [
        o
        for o in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
        if o[0] != "equal"
    ]
    if not ops:
        return None
    i1, i2, j1, j2 = ops[0][1], ops[-1][2], ops[0][3], ops[-1][4]
    if i2 - i1 > MAX_LINES or j2 - j1 > MAX_LINES:
        return None
    before = "\n".join(x.strip() for x in a[i1:i2])
    after = "\n".join(x.strip() for x in b[j1:j2])
    context = "\n".join(
        a[max(0, i1 - 2) : i1] + [">>> changed:"] + a[i1:i2] + ["<<<"] + a[i2 : i2 + 2]
    )
    return before, after, context


def qikly_pool(src, misses):
    """(pool, ambiguous): the misses that can be rebuilt, and how many were left out as ambiguous.

    qikly's result names a miss by file, line and a short description. When two sites on one line have
    the same description (for example two integer 0 on a line), the result does not say which one was
    missed, so showing either could be the wrong change. Those misses are left out, and counted.
    """
    pool, used, ambiguous = [], set(), 0
    for miss in misses:
        family, line, desc = miss.get("family"), int(miss["line"]), miss.get("change", "")
        if family not in FAMILIES:
            continue
        spans = qm.site_spans(src, family)
        candidates = []
        for index in range(qm.count_sites(src, family)):
            if (family, index) in used or spans[index][0] != line:
                continue
            mutant, applied = qm.make_mutant(src, index, family)
            if mutant is not None and (f"{desc}, line {line}" == applied or desc in str(applied)):
                candidates.append((index, mutant))
        if len(candidates) > 1:
            ambiguous += 1
            continue
        if candidates:
            index, mutant = candidates[0]
            used.add((family, index))
            item = shown(src, mutant)
            if item:
                pool.append((line, item))
    return pool, ambiguous


def _function_spans(text):
    spans = {}

    def walk(node, cls):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                walk(child, child.name)
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                start = min([child.lineno] + [d.lineno for d in child.decorator_list])
                spans.setdefault((cls, child.name), []).append((start, child.end_lineno))
            else:
                walk(child, cls)

    walk(ast.parse(text), None)
    return spans


def _resolve_line(src_lines, spans, survivor):
    """The line a mutmut survivor changes, found from its function name and the first '-' line of its diff."""
    tail = survivor["mutant"].split(".")[-1].rsplit("__mutmut_", 1)[0]
    sep = chr(0x1C1)
    if sep in tail:
        parts = tail.split(sep)
        key = (parts[1], parts[2])
    else:
        key = (None, tail[2:])
    old, first, started = [], None, False
    for row in (survivor.get("diff") or "").split("\n"):
        if row.startswith("@@"):
            if started:
                break
            started = True
            continue
        if not started or row.startswith("+"):
            continue
        if row.startswith("-") and first is None:
            first = len(old)
        old.append(row[1:].strip())
    if first is None:
        return None
    for low, high in spans.get(key, []):
        for i in range(low - 1, high):
            j = i - first
            if j >= 0 and src_lines[i].strip() == old[first]:
                if all(
                    j + k < len(src_lines) and (src_lines[j + k].strip() == o or not o)
                    for k, o in enumerate(old)
                ):
                    return i + 1
    return None


def mutmut_pool(src, survivors):
    lines = [x.rstrip() for x in src.split("\n")]
    spans = _function_spans(src)
    pool = []
    for survivor in survivors:
        line = _resolve_line(lines, spans, survivor)
        if not line:
            continue
        diff = survivor["diff"].split("\n")
        start = next((i for i, row in enumerate(diff) if row.startswith("@@")), None)
        if start is None:
            continue
        minus, plus = [], []
        for row in diff[start + 1 :]:
            if row.startswith("@@"):
                break
            if row.startswith("-"):
                minus.append(row[1:])
            elif row.startswith("+"):
                plus.append(row[1:])
        i = line - 1
        if not minus or [m.strip() for m in minus] != [
            x.strip() for x in lines[i : i + len(minus)]
        ]:
            continue
        shift = (len(lines[i]) - len(lines[i].lstrip())) - (len(minus[0]) - len(minus[0].lstrip()))
        new = [(" " * max(shift, 0) + p) if p.strip() else p for p in plus]
        try:
            mutated = ast.unparse(ast.parse("\n".join(lines[:i] + new + lines[i + len(minus) :])))
        except SyntaxError:
            continue
        item = shown(src, mutated)
        if item:
            pool.append((line, item))
    return pool


def draw(pool, rng, per):
    pool = sorted(pool, key=lambda t: (t[0], t[1][0], t[1][1]))
    seen, unique = set(), []
    for entry in pool:
        key = (entry[0], entry[1][0], entry[1][1])
        if key not in seen:
            seen.add(key)
            unique.append(entry)
    return rng.sample(unique, min(per, len(unique))), len(unique)


def build(src, name, misses, survivors, seed, per):
    rng = random.Random(f"{seed}-{name}")
    q_all, ambiguous = qikly_pool(src, misses)
    q_pick, q_pool = draw(q_all, rng, per)
    m_pick, m_pool = draw(mutmut_pool(src, survivors), rng, per)
    merged = {}
    for tool, pick in (("qikly", q_pick), ("mutmut", m_pick)):
        for line, (before, after, context) in pick:
            merged.setdefault((line, before, after), {"context": context, "tools": []})[
                "tools"
            ].append(tool)
    items = list(merged.items())
    rng.shuffle(items)
    return items, {
        "qikly": (len(q_pick), q_pool),
        "mutmut": (len(m_pick), m_pool),
        "qikly_ambiguous_left_out": ambiguous,
    }


def render(items, source_file):
    out = ["# Items to read (the two tools are not named)", ""]
    out.append(
        "For each item, ask: could a good test tell the original from the changed code, and would you write it? "
        "Write your answers down before you open key.json."
    )
    for n, ((line, before, after), data) in enumerate(items, 1):
        out += ["", f"## Item {n}: {source_file}, line {line}", "", "```diff"]
        out += ["- " + x for x in before.split("\n")] + ["+ " + x for x in after.split("\n")]
        out += ["```", "", "Context:", "", "```python", data["context"], "```"]
    return "\n".join(out) + "\n"


def main(source_file, name, qikly_doc, survivors_file, out_dir, seed, per):
    src = Path(source_file).read_text(encoding="utf-8", errors="replace")
    document = json.loads(Path(qikly_doc).read_text(encoding="utf-8"))
    survivors = json.loads(Path(survivors_file).read_text(encoding="utf-8"))
    items, sizes = build(src, name, document.get("misses") or [], survivors, seed, int(per))
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "items.md").write_text(render(items, Path(source_file).name), encoding="utf-8")
    key = {f"Item {n}": data["tools"] for n, (_, data) in enumerate(items, 1)}
    (out / "key.json").write_text(
        json.dumps({"tools_by_item": key, "drawn_and_pool": sizes}, indent=1), encoding="utf-8"
    )
    print(json.dumps({"items": len(items), "drawn_and_pool": sizes}))


if __name__ == "__main__":
    main(*sys.argv[1:8])
