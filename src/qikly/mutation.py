"""
Deliberate faults, planted one at a time, so a suite can be scored.

Mutation testing is the oldest honest answer to "is this suite any good":
break the implementation in one known place, re-run the suite, and see whether
it notices. A suite that still passes has a gap at that exact point, and a
suite that fails has just proved it was testing something.

The operators live here, in the shipped package, because two callers need
them and they must not drift apart: `qikly --score-suite`, which gives a user
this measurement for their own task, and the research harness in
`research/mutation_test.py`, whose published results were produced by these
same swaps.

## The honest caveat, which belongs to the method and not to this code

Some mutants are semantically equivalent to the original and no test can catch
them. There is no general way to identify which, so a share of every "missed"
count is undetectable by construction, and a measured miss rate is an upper
bound rather than an estimate.
"""

import ast
import collections
import functools
import re


# Swaps chosen to stay syntactically valid and to mirror the bug classes the
# findings taxonomy actually records: boundary conditions that are off by one
# inclusive/exclusive step (insufficient_strictness), inverted predicates, and
# constants that shift a threshold.
_CMP_SWAP = {
    ast.Lt: ast.LtE,
    ast.LtE: ast.Lt,
    ast.Gt: ast.GtE,
    ast.GtE: ast.Gt,
    ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq,
    ast.In: ast.NotIn,
    ast.NotIn: ast.In,
    ast.Is: ast.IsNot,
    ast.IsNot: ast.Is,
}
_BOOL_SWAP = {ast.And: ast.Or, ast.Or: ast.And}
# The "behaviour" family: faults in what a function computes or returns. Only the
# swaps that compile and that a test of the result can see; a changed string
# or a dropped break are left out on purpose, because most of those change
# nothing a test could be expected to pin and would bury the real misses.
# A swap on a string, bytes, list or tuple operand is left out too: `"a" - x`
# compiles but always raises, so any test that merely runs the line catches it.
_ARITH_SWAP = {ast.Add: ast.Sub, ast.Sub: ast.Add, ast.Mult: ast.Div, ast.Div: ast.Mult}


def _sequence_operand(node):
    """A literal string, bytes, list or tuple, which a numeric swap would only break."""
    if isinstance(node, ast.Constant):
        return isinstance(node.value, (str, bytes))
    return isinstance(node, (ast.JoinedStr, ast.List, ast.Tuple, ast.ListComp))


_NORMALISERS = {"strip", "lstrip", "rstrip", "lower", "upper", "casefold", "title"}

# Two fault families, because they answer different questions.
#
# "arithmetic" perturbs existing computation: a comparison operator, a boolean
# connective, a constant. It is the classic mutation-testing set and it probes
# whether a suite pins down the logic it already covers.
#
# "validation" perturbs the code's strictness: it disables a guard, strips the
# anchors off a regex, drops a normalisation call, or swallows a raise. Those
# four map onto the finding categories the criteria-refinement loop actually
# produces (insufficient_strictness, parsing_looseness, domain_normalization,
# silent_failure), which the arithmetic family does not touch. Comparing
# refined criteria against arithmetic faults asks a question refinement was
# never about; this family is the one that matches the hypothesis.
# Operators print as operators. These descriptions go straight into the report
# a user reads, and `GtE -> Gt` is a Python AST class name: the one time it
# mattered most it was describing a discount tier's `>=`, on the most valuable
# line in the report, in a notation only somebody who knows the ast module can
# read. The same report already says "guard disabled" in plain English.
_SYMBOL = {
    "Eq": "==",
    "NotEq": "!=",
    "Lt": "<",
    "LtE": "<=",
    "Gt": ">",
    "GtE": ">=",
    "Is": "is",
    "IsNot": "is not",
    "In": "in",
    "NotIn": "not in",
    "And": "and",
    "Or": "or",
    "Add": "+",
    "Sub": "-",
    "Mult": "*",
    "Div": "/",
}


def _reads_as(name):
    """The operator a reader would recognise, or the node name if unmapped."""
    return _SYMBOL.get(name, name)


FAMILIES = ("arithmetic", "validation")

# More kinds of fault, planted only when asked for (`--score-kinds`), because a
# default family would reorder the seeded sample and move every score made before it.
# A blind judging of mutmut's survivors found each worth a different amount, so each
# keeps the changes judged to matter and leaves out the ones that did not:
#   arguments  an argument dropped from a call
#   none       a value replaced by None
#   strings    a string's text changed
#   loops      a break swapped for a continue, or the reverse (added later, not
#              part of that judging, and with nothing left out)
EXTRA_FAMILIES = ("arguments", "none", "strings", "loops")

_LOG_ATTRS = frozenset(
    (
        "debug",
        "info",
        "warning",
        "warn",
        "error",
        "critical",
        "exception",
        "log",
        "format",
        "getLogger",
    )
)


def _is_message_call(node):
    """print, logging, warnings.warn and str.format: text for a reader, not behaviour."""
    func = node.func
    if isinstance(func, ast.Name):
        return func.id in ("print", "warn")
    return isinstance(func, ast.Attribute) and func.attr in _LOG_ATTRS


def _is_super_init(node):
    func = node.func
    return (
        isinstance(func, ast.Attribute)
        and isinstance(func.value, ast.Call)
        and isinstance(func.value.func, ast.Name)
        and func.value.func.id == "super"
    )


def _is_none(node):
    return isinstance(node, ast.Constant) and node.value is None


def _local_functions(tree):
    """name -> the one def in this module it can mean, or None when two share a name.

    A class name stands for its __init__, so `Row(row, tags=tags)` can be checked."""
    found = {}

    def add(name, fn, method):
        found[name] = None if name in found else (fn, method)

    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    add(item.name, item, True)
                    if item.name == "__init__":
                        add(node.name, item, True)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            add(node.name, node, False)
    return found


def _callee_name(node):
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        if func.value.id in ("self", "cls"):
            return func.attr
    return None


def _positional_defaults(fn, method):
    """For each positional parameter the call fills, whether it has a default."""
    args = fn.args
    params = list(args.posonlyargs) + list(args.args)
    if method and params and params[0].arg in ("self", "cls"):
        params = params[1:]
    start = len(params) - len(args.defaults)
    return [i >= start for i in range(len(params))]


def _keyword_default(fn, name):
    """The default expression of a parameter taken by keyword, or None."""
    args = fn.args
    params = list(args.posonlyargs) + list(args.args)
    offset = len(params) - len(args.defaults)
    for i, p in enumerate(params):
        if p.arg == name and i >= offset:
            return args.defaults[i - offset]
    for p, default in zip(args.kwonlyargs, args.kw_defaults):
        if p.arg == name and default is not None:
            return default
    return None


def _keyword_is_required(fn, name):
    """True when the parameter exists and has no default, so leaving it out is a TypeError."""
    args = fn.args
    params = list(args.posonlyargs) + list(args.args)
    offset = len(params) - len(args.defaults)
    for i, p in enumerate(params):
        if p.arg == name:
            return i < offset
    for p, default in zip(args.kwonlyargs, args.kw_defaults):
        if p.arg == name:
            return default is None
    return False


def _removable_arguments(node, local):
    """[(kind, index)] of the arguments of this call whose removal changes behaviour.

    A keyword argument can always go unless it is None or the parameter's own default.
    A positional one goes only when it is the last, and the callee is defined in this
    module with a default for that parameter: otherwise dropping it is a TypeError that
    any test running the line catches, which says nothing about what the suite checks."""
    if _is_message_call(node) or _is_super_init(node):
        return []
    found = local.get(_callee_name(node)) if local is not None else None
    out = []
    for i, kw in enumerate(node.keywords):
        if kw.arg is None or _is_none(kw.value):
            continue
        if found:
            default = _keyword_default(found[0], kw.arg)
            if default is not None and ast.dump(default) == ast.dump(kw.value):
                continue
            if _keyword_is_required(found[0], kw.arg):
                continue
        out.append(("kw", i))
    if (
        found
        and node.args
        and not any(isinstance(a, ast.Starred) for a in node.args)
        and not _is_none(node.args[-1])
    ):
        defaults = _positional_defaults(*found)
        last = len(node.args) - 1
        if last < len(defaults) and defaults[last]:
            out.append(("pos", last))
    return out


def _is_prose(text):
    """A sentence: three or more words made of letters. A message for a reader, not a value."""
    return len(re.findall(r"[A-Za-z]{2,}", text)) >= 3


def _none_target(node):
    """A value worth replacing with None: not a constant, a message, or an empty container."""
    if isinstance(node, (ast.Constant, ast.JoinedStr, ast.Starred, ast.Lambda)):
        return False
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)) and not node.elts:
        return False
    if isinstance(node, ast.Dict) and not node.keys:
        return False
    return True


# "behaviour" is planted only on the lines a pull request changes (`--changed-since`),
# which is where a change that touched only a `not` or a returned value used to read as
# "nothing to score". On a whole module most of its faults are caught by any test that
# merely runs the line, which would lower every score made before it, so a whole-module
# score keeps the two families above and stays comparable with earlier releases.
PR_FAMILIES = FAMILIES + ("behaviour",)


def _is_guard(node):
    """An `if` that rejects, raises, skips or records a problem."""
    for sub in ast.walk(node):
        if isinstance(sub, (ast.Raise, ast.Continue)):
            return True
        if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute):
            if sub.func.attr == "append":
                return True
    return False


def _looks_like_regex(v):
    return (
        isinstance(v, str)
        and ("^" in v or "$" in v)
        and any(t in v for t in ("\\d", "\\w", "\\s", "[", "+", "*", "(", "{"))
    )


_ANCHORED_CALLS = {"match": {"^"}, "fullmatch": {"^", "$"}}


def _is_re(node, attr):
    return (
        isinstance(node, ast.Attribute)
        and node.attr == attr
        and isinstance(node.value, ast.Name)
        and node.value.id == "re"
    )


def _redundant_anchors(tree):
    """
    The anchors in each pattern constant that change nothing, by id of the
    constant: `^` on a pattern only ever given to `match`, which anchors at
    the start already, and `$` too for `fullmatch`. Stripping those planted a
    fault no test can catch, and asked a question nobody could answer: all
    five of validators' card patterns were reported missed for it.

    Only usage that can be read for certain counts: `re.match(P, ...)`,
    `re.compile(P).match(s)`, and a name bound to `re.compile(P)` whose every
    use in the module is `.match(s)` or `.fullmatch(s)`. Never with a start
    position, `.match(s, 2)`, where `^` does not match at all; and never a
    public module-level name, which another module may give to `.search`.
    """
    out = {}
    compiled = {}  # name -> constants compiled into it

    def from_start(call):
        """A compiled pattern's match from the start of the string."""
        return len(call.args) <= 1 and not any(k.arg in ("pos", "endpos") for k in call.keywords)

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        for attr, anchors in _ANCHORED_CALLS.items():
            if _is_re(node.func, attr) and node.args and isinstance(node.args[0], ast.Constant):
                out[id(node.args[0])] = set(anchors)
            if (
                isinstance(node.func, ast.Attribute)
                and node.func.attr == attr
                and isinstance(node.func.value, ast.Call)
                and _is_re(node.func.value.func, "compile")
                and node.func.value.args
                and isinstance(node.func.value.args[0], ast.Constant)
                and from_start(node)
            ):
                out[id(node.func.value.args[0])] = set(anchors)
    module_level = {id(n) for n in tree.body} if isinstance(tree, ast.Module) else set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and isinstance(node.value, ast.Call)
            and _is_re(node.value.func, "compile")
            and node.value.args
            and isinstance(node.value.args[0], ast.Constant)
        ):
            name = node.targets[0].id
            if id(node) in module_level and not name.startswith("_"):
                continue
            compiled.setdefault(name, []).append(node.value.args[0])
    if not compiled:
        return out
    # Every load of each name, and what it is used for.
    uses = {name: [] for name in compiled}
    methods = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id in uses
        ):
            methods.add(id(node.func.value))
            uses[node.func.value.id].append(node.func.attr if from_start(node) else None)
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Name)
            and node.id in uses
            and isinstance(node.ctx, ast.Load)
            and id(node) not in methods
        ):
            uses[node.id].append(None)  # passed on, returned: unknown use
    for name, constants in compiled.items():
        used = uses[name]
        if not used or any(u not in _ANCHORED_CALLS for u in used):
            continue
        anchors = set.intersection(*(_ANCHORED_CALLS[u] for u in used))
        for constant in constants:
            out[id(constant)] = anchors
    return out


def _type_name_strings(node):
    """The strings in an annotation that name a type, such as "int" in `list["int"]`.

    Not a `Literal` choice or an `Annotated` note: code can read those at run time."""
    if isinstance(node, ast.Constant):
        return [node] if isinstance(node.value, str) else []
    if isinstance(node, ast.Subscript):
        base = node.value
        name = getattr(base, "attr", getattr(base, "id", None))
        if name == "Literal":
            return []
        inner = node.slice
        if name == "Annotated" and isinstance(inner, ast.Tuple) and inner.elts:
            inner = inner.elts[0]
        return _type_name_strings(inner)
    return [s for child in ast.iter_child_nodes(node) for s in _type_name_strings(child)]


def _is_dunder_all(node):
    return isinstance(node, ast.Name) and node.id == "__all__"


def _listed_strings(node):
    """The entries written out in a list or tuple, or in several joined with `+`."""
    if isinstance(node, (ast.List, ast.Tuple)):
        return [e for e in node.elts if isinstance(e, ast.Constant)]
    if isinstance(node, ast.BinOp):
        return _listed_strings(node.left) + _listed_strings(node.right)
    return []


def _unscorable_strings(tree):
    """
    The strings, by id, whose change no test can be expected to catch: a type
    written as a string, the "__main__" that `__name__` is compared with, and
    the entries of `__all__`.
    """
    found = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.arg, ast.AnnAssign)) and node.annotation:
            found += _type_name_strings(node.annotation)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.returns:
            found += _type_name_strings(node.returns)
        if isinstance(node, ast.Compare) and isinstance(node.ops[0], (ast.Eq, ast.NotEq)):
            pair = (node.left, node.comparators[0])
            if any(isinstance(n, ast.Name) and n.id == "__name__" for n in pair):
                found += [n for n in pair if isinstance(n, ast.Constant) and n.value == "__main__"]
        if isinstance(node, ast.Assign) and any(_is_dunder_all(t) for t in node.targets):
            found += _listed_strings(node.value)
        if isinstance(node, (ast.AnnAssign, ast.AugAssign)) and _is_dunder_all(node.target):
            found += _listed_strings(node.value)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and _is_dunder_all(node.func.value)
            and node.func.attr in ("append", "extend")
        ):
            for arg in node.args:
                found += [arg] if node.func.attr == "append" else _listed_strings(arg)
    return {id(n) for n in found}


class _Mutator(ast.NodeTransformer):
    """Applies exactly the nth candidate mutation of one family, nothing else."""

    def __init__(self, target, family="arithmetic"):
        self.target = target
        self.family = family
        self.seen = -1
        self.applied = None
        self.spans = []
        # (kind, line, (line, byte offset) of the changed part) per candidate
        self.found = []
        self.redundant = {}
        self.unscorable = set()
        self.local = None

    def visit_Module(self, node):
        self.redundant = _redundant_anchors(node)
        self.unscorable = _unscorable_strings(node) if self.family == "strings" else set()
        self.local = _local_functions(node) if self.family == "arguments" else None
        self.generic_visit(node)
        return node

    def visit_FunctionDef(self, node):
        # A __repr__ or __str__ is text for a reader: nothing in it is worth changing.
        if self.family in ("none", "strings") and node.name in ("__repr__", "__str__"):
            return node
        self.generic_visit(node)
        return node

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_JoinedStr(self, node):
        # An f-string is a message; its literal parts are not worth changing.
        if self.family in ("none", "strings"):
            return node
        self.generic_visit(node)
        return node

    def visit_Assert(self, node):
        # The message of an assert is text for a reader: only the test is worth changing.
        if self.family == "strings":
            node.test = self.visit(node.test)
            return node
        self.generic_visit(node)
        return node

    def visit_Expr(self, node):
        # A docstring, or a bare string, is documentation.
        if (
            self.family == "strings"
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            return node
        self.generic_visit(node)
        return node

    def visit_Assign(self, node):
        self.generic_visit(node)
        if (
            self.family == "none"
            and len(node.targets) == 1
            and isinstance(node.targets[0], (ast.Name, ast.Attribute, ast.Subscript))
            and _none_target(node.value)
        ):
            if self._hit("assigned value replaced by None", node, over=node.value):
                node.value = ast.copy_location(ast.Constant(value=None), node.value)
        return node

    def _hit(self, kind, node=None, over=None, at=None):
        """Record the nth candidate, and where it is.

        The line number matters in the report rather than here. A module with
        two 100s in it produced two rows reading "int 100 -> 101", identically,
        and a reader handed that report cannot tell which line each refers to.
        Two rows that look the same look like a bug in the tool.
        """
        self.seen += 1
        # The lines each candidate covers, for --changed-since, all of them in
        # one pass: `over` is the part rewritten when that is smaller than the
        # node, as an `if`'s condition is.
        where = over if over is not None else node
        first = getattr(where, "lineno", None)
        self.spans.append((first, getattr(where, "end_lineno", None) or first) if first else None)
        line = getattr(node, "lineno", None)
        # Where the changed part starts, to tell two faults on one line apart.
        # `at` is for a change whose own node starts where another one does,
        # as both `+` in `a + b + c` do.
        spot = at if at is not None else where
        if not isinstance(spot, tuple):
            spot = (getattr(spot, "lineno", None), getattr(spot, "col_offset", None))
        self.found.append((kind, line, spot))
        if self.seen == self.target:
            self.applied = "%s, line %d" % (kind, line) if line else kind
            return True
        return False

    # ------------------------------------------------------- arithmetic ----
    def visit_Compare(self, node):
        self.generic_visit(node)
        if self.family != "arithmetic":
            return node
        if len(node.ops) == 1 and type(node.ops[0]) in _CMP_SWAP:
            old = type(node.ops[0])
            if self._hit(
                f"{_reads_as(old.__name__)} became {_reads_as(_CMP_SWAP[old].__name__)}",
                node,
                at=node.comparators[0],
            ):
                node.ops = [_CMP_SWAP[old]()]
        return node

    def visit_BoolOp(self, node):
        self.generic_visit(node)
        if self.family != "arithmetic":
            return node
        if type(node.op) in _BOOL_SWAP:
            old = type(node.op)
            if self._hit(
                f"{_reads_as(old.__name__)} became {_reads_as(_BOOL_SWAP[old].__name__)}",
                node,
                at=node.values[1],
            ):
                node.op = _BOOL_SWAP[old]()
        return node

    # ------------------------------------------------------- both ----------
    def visit_Constant(self, node):
        if self.family == "strings":
            if (
                isinstance(node.value, str)
                and node.value.strip()
                and not _is_prose(node.value)
                and id(node) not in self.unscorable
            ):
                if self._hit("string text changed", node):
                    return ast.copy_location(ast.Constant(value="XX" + node.value + "XX"), node)
            return node
        if self.family == "arithmetic":
            if isinstance(node.value, bool):
                if self._hit(f"bool {node.value} -> {not node.value}", node):
                    return ast.copy_location(ast.Constant(value=not node.value), node)
            elif isinstance(node.value, int):
                if self._hit(f"int {node.value} -> {node.value + 1}", node):
                    return ast.copy_location(ast.Constant(value=node.value + 1), node)
            return node
        if self.family != "validation":
            return node

        # validation: a regex that no longer anchors matches substrings, so a
        # malformed value with a valid fragment inside it starts passing.
        if _looks_like_regex(node.value):
            redundant = self.redundant.get(id(node), set())
            loosened = node.value
            if "^" not in redundant:
                loosened = loosened.lstrip("^")
            if "$" not in redundant and loosened.endswith("$"):
                # Not an escaped `\$`, a literal dollar: stripping it left a
                # pattern ending in a lone backslash, which does not compile,
                # and that broken mutant counted as a fault caught.
                body = loosened[:-1]
                if (len(body) - len(body.rstrip("\\"))) % 2 == 0:
                    loosened = body
            if loosened != node.value and self._hit("regex anchors stripped", node):
                return ast.copy_location(ast.Constant(value=loosened), node)
        return node

    # ------------------------------------------------------- validation ----
    def visit_If(self, node):
        self.generic_visit(node)
        if self.family != "validation":
            return node
        if _is_guard(node):
            if self._hit("guard disabled", node, over=node.test):
                node.test = ast.copy_location(ast.Constant(value=False), node.test)
        return node

    def visit_Call(self, node):
        if self.family in ("none", "strings") and (_is_message_call(node) or _is_super_init(node)):
            return node
        self.generic_visit(node)
        if self.family == "arguments":
            for kind, i in _removable_arguments(node, self.local):
                if kind == "kw":
                    name = node.keywords[i].arg
                    value = node.keywords[i].value
                    if self._hit(f"argument `{name}` removed from a call", node, at=value):
                        del node.keywords[i]
                        return node
                elif self._hit("last argument removed from a call", node, at=node.args[-1]):
                    node.args.pop()
                    return node
            return node
        if self.family == "none":
            for i, arg in enumerate(node.args):
                if _none_target(arg) and self._hit("argument replaced by None", node, over=arg):
                    node.args[i] = ast.copy_location(ast.Constant(value=None), arg)
                    return node
            for kw in node.keywords:
                if (
                    kw.arg is not None
                    and _none_target(kw.value)
                    and self._hit(f"argument `{kw.arg}` replaced by None", node, over=kw.value)
                ):
                    kw.value = ast.copy_location(ast.Constant(value=None), kw.value)
                    return node
            return node
        if self.family != "validation":
            return node
        # x.strip() -> x, so one code path stops normalising while others do.
        if (
            isinstance(node.func, ast.Attribute)
            and node.func.attr in _NORMALISERS
            and not node.args
            and not node.keywords
        ):
            # The method's name: in `x.strip().strip()` both calls start at `x`.
            name = (node.func.end_lineno, node.func.end_col_offset - len(node.func.attr))
            if self._hit(f".{node.func.attr}() dropped", node, at=name):
                return node.func.value
        return node

    def visit_Raise(self, node):
        if self.family != "validation":
            return node
        if self._hit("raise swallowed", node):
            return ast.copy_location(ast.Pass(), node)
        return node

    # ------------------------------------------------------- behaviour ------
    def visit_UnaryOp(self, node):
        self.generic_visit(node)
        # `not not x` has two sites that would read the same; the inner one is enough.
        if isinstance(node.operand, ast.UnaryOp) and isinstance(node.operand.op, ast.Not):
            return node
        if self.family == "behaviour" and isinstance(node.op, ast.Not):
            if self._hit("not removed", node):
                return ast.copy_location(node.operand, node)
        return node

    def visit_BinOp(self, node):
        self.generic_visit(node)
        if (
            self.family == "behaviour"
            and type(node.op) in _ARITH_SWAP
            and not _sequence_operand(node.left)
            and not _sequence_operand(node.right)
        ):
            old = type(node.op)
            if self._hit(
                "%s became %s" % (_reads_as(old.__name__), _reads_as(_ARITH_SWAP[old].__name__)),
                node,
                at=node.right,
            ):
                node.op = _ARITH_SWAP[old]()
        return node

    def visit_AugAssign(self, node):
        self.generic_visit(node)
        if (
            self.family == "behaviour"
            and type(node.op) in _ARITH_SWAP
            and not _sequence_operand(node.value)
        ):
            old = type(node.op)
            if self._hit(
                "%s= became %s=" % (_reads_as(old.__name__), _reads_as(_ARITH_SWAP[old].__name__)),
                node,
                at=node.value,
            ):
                node.op = _ARITH_SWAP[old]()
        return node

    def visit_Return(self, node):
        self.generic_visit(node)
        # A constant or a bare name (`self`, a local) is left alone: replacing it with None is
        # often the same behaviour, and a computed value is what a test should pin.
        if (
            self.family == "behaviour"
            and node.value is not None
            and not isinstance(node.value, (ast.Constant, ast.Name))
        ):
            if self._hit("return value replaced by None", node):
                return ast.copy_location(ast.Return(value=ast.Constant(value=None)), node)
        return node

    def visit_Break(self, node):
        if self.family == "loops" and self._hit("break became continue", node):
            return ast.copy_location(ast.Continue(), node)
        return node

    def visit_Continue(self, node):
        if self.family == "loops" and self._hit("continue became break", node):
            return ast.copy_location(ast.Break(), node)
        return node


def count_sites(source, family="arithmetic"):
    tree = ast.parse(source)
    m = _Mutator(-1, family)
    m.visit(tree)
    return m.seen + 1


def site_spans(source, family="arithmetic"):
    """(first line, last line) of every candidate of one family, in index order."""
    m = _Mutator(-1, family)
    m.visit(ast.parse(source))
    return m.spans


@functools.lru_cache(maxsize=16)
def _names(source, family):
    """
    The description of every candidate of one family, in index order.

    One line can hold the same change twice: `return a % 12 + b % 12` used to
    give "int 12 -> 13, line 2" for both ends. Such twins, and only they, also
    say their column. Twins are counted over the whole file, so a fault has the
    same name whether every line is scored or only the changed ones.
    """
    m = _Mutator(-1, family)
    m.visit(ast.parse(source))
    twins = collections.Counter((kind, line) for kind, line, _ in m.found)
    lines = re.split("\r\n|\r|\n", source)
    names, used = [], collections.Counter()
    for kind, line, (at_line, offset) in m.found:
        name = "%s, line %d" % (kind, line) if line else kind
        if line and twins[(kind, line)] > 1 and at_line and offset is not None:
            # ast counts bytes; a reader's editor counts characters.
            before = lines[at_line - 1].encode("utf-8")[:offset]
            name += ", column %d" % (len(before.decode("utf-8", "replace")) + 1)
            if at_line != line:
                name += " of line %d" % at_line
        used[name] += 1
        if used[name] > 1:
            name += " (%d)" % used[name]
        names.append(name)
    return tuple(names)


def make_mutant(source, index, family="arithmetic"):
    """Returns (mutated_source, description) or (None, None) if index is out of range."""
    tree = ast.parse(source)
    m = _Mutator(index, family)
    tree = m.visit(tree)
    if m.applied is None:
        return None, None
    ast.fix_missing_locations(tree)
    try:
        return ast.unparse(tree), _names(source, family)[index]
    except Exception:
        return None, None
