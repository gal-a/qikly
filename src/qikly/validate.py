"""
Checking a task file without calling anything.

This exists because a pre-commit hook has to be free and fast. `--check-criteria`
already looks for contradictions between the requirements and the criteria, but
it costs a model call per task, and a hook that bills you on every commit is a
hook people uninstall on the second day.

So this is the offline half: everything about a task file that can be known
from the file itself. It catches the errors that otherwise surface twenty
minutes and several dollars into a run, which is the worst possible moment to
learn that a task_id was misspelled.

## What it checks, and why each one has cost someone a run

**It parses.** A YAML error is found now rather than at the first prompt.

**The required sections are present.** A missing `interface` produces tests that
reference functions nobody agreed on.

**`acceptance_criteria` is a list of non-empty strings.** A single string
instead of a list silently becomes a bar of one criterion made of every rule
run together, which then generates one enormous test.

**Every input file exists.** A fixture path that does not resolve fails at the
first test run, after the suites have already been generated and paid for.

**No scaffold placeholder is left.** Advisory. A file with `TODO` still in its
requirements or criteria passes every other check, and a run would hand the
placeholder to the agents as the specification.

**The data can reach the criteria.** Advisory. A criterion naming values no
input row contains produces a test that passes whatever the code does, and
nothing in a normal run says so. `--propose-fixtures` answers the richer
question, which rows would fix it, at the price of a model call.

**The criteria name boundary values.** Advisory, not an error. A criterion
phrased "reject large amounts" produces a test at some arbitrary large number;
"100 is accepted and 101 is rejected" forces the boundary. This is the single
highest-leverage habit in writing a bar, and it is invisible until you measure
what the suite misses.
"""

import os
import re

import yaml

REQUIRED = ("task_id", "requirements", "interface")


class Note(str):
    """
    A warning that remembers what it is about.

    `render` collapses the same finding repeated across many tasks, and to do
    that it has to know which warnings are the same finding. Parsing that back
    out of the rendered message would mean writing a regex against our own
    prose. A str subclass carries the key instead, and stays a str for every
    caller that only counts warnings or greps one for a substring.
    """

    def __new__(cls, text, group=None):
        note = super().__new__(cls, text)
        note.group = group
        return note


# A criterion carrying a number, a quoted literal or a comparison is naming
# something checkable. One made only of adjectives is not.
_CONCRETE = re.compile(r"\d|\"[^\"]+\"|'[^']+'|>=|<=|==|\bexactly\b|\bempty\b", re.IGNORECASE)

# Words that describe a bar without setting one.
_VAGUE = (
    "appropriate",
    "reasonable",
    "sensible",
    "properly",
    "correctly",
    "gracefully",
    "as needed",
    "if necessary",
    "valid data",
    "large",
    "small",
    "quickly",
    "efficiently",
)

# What a scaffold writes where only the author can fill in, matched by its own
# shape (`TODO:` and `TODO one line summary`) so a requirement that merely
# mentions TODO comments is not flagged. A file still carrying
# one passes every other check here, and a run would send the placeholder to the
# agents as the specification.
_TODO = re.compile(r"\bTODO(?::|\s+one line summary)")


def _input_exists(relative):
    """
    Whether a task's declared input can be found, the way a run finds it.

    Declared paths carry the private prefix, e.g.
    "inputs_private/data/CALC_TAX/input_01.csv", and a bundled task's fixtures
    live inside the package until a run copies them out. Checking only the
    literal path therefore reported every shipped task as broken on a fresh
    install: twenty errors, all false, from the command recommended as a
    pre-commit hook.
    """
    from qikly.paths import DEFAULT_PRIVATE_DIR, resolve_input

    if os.path.isfile(relative):
        return True
    parts = relative.replace("\\", "/").split("/")
    if parts and parts[0] in (DEFAULT_PRIVATE_DIR, "inputs_public"):
        return os.path.isfile(resolve_input("/".join(parts[1:])))
    return False


def _readable_input(relative):
    """
    The path a declared input can actually be read from, or None.

    `_input_exists` answers the yes-or-no question the error check needs;
    this returns the location, because the reachability check has to open the
    file. Same two rules, in the same order, so the two never disagree about
    whether a fixture is present.
    """
    from qikly.paths import DEFAULT_PRIVATE_DIR, resolve_input

    if os.path.isfile(relative):
        return relative
    parts = relative.replace("\\", "/").split("/")
    if parts and parts[0] in (DEFAULT_PRIVATE_DIR, "inputs_public"):
        resolved = resolve_input("/".join(parts[1:]))
        if os.path.isfile(resolved):
            return resolved
    return None


def _header_only(path):
    """Whether a CSV or TSV holds a header line and no rows."""
    if not path or not path.lower().endswith((".csv", ".tsv")):
        return False
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as handle:
            lines = [line for line in handle if line.strip()]
    except OSError:
        return False
    return len(lines) == 1


def _yaml_problem(exc, raw):
    """YAML's complaint, with the line it is on and the usual cause named."""
    problem = getattr(exc, "problem", None)
    context = getattr(exc, "context", None)
    # The first line of str(exc) is the context ("while scanning ..."); the
    # problem itself, the part that says what is wrong, came after it.
    said = ", ".join(p for p in (problem, context) if p) or str(exc).split("\n")[0]
    mark = getattr(exc, "problem_mark", None)
    if mark is None:
        return said
    lines = (raw or "").split("\n")
    if context and "quoted scalar" in context and getattr(exc, "context_mark", None):
        # An unclosed quote: YAML notices lines later; the quote is where
        # the context mark is.
        opened = exc.context_mark.line
        text = lines[opened].strip()[:50] if opened < len(lines) else ""
        return (
            f"a quote opened on line {opened + 1} is never closed: {text!r}. "
            f"Close it at the end of that line"
        )
    # The mark can land on the line after the one at fault, so show both.
    start = max(mark.line - 1, 0)
    near = lines[start : mark.line + 1]
    shown = "; ".join(
        f"line {start + n + 1}: {l.strip()[:50]!r}" for n, l in enumerate(near) if l.strip()
    )
    hint = ""
    if "\t" in said or any("\t" in l for l in near):
        hint = ". There is a tab on one of these lines, and YAML needs spaces"
    elif re.search(r"block (mapping|collection|end)|block sequence", said):
        hint = ". Check the indent of these lines: each `- ` item lines up with the ones beside it"
    return f"{said}, near {shown}{hint}"


def _as_written(raw, item):
    """
    The text of the `- ` line that YAML read as `item`, as the person typed
    it. Rebuilt from the parsed value it came out changed: `yes` as True,
    1.50 as 1.5, an accented letter as \\u00e9.
    """
    for line in (raw or "").split("\n"):
        found = re.match(r"^[ \t]*-[ \t]+(.+?)[ \t]*$", line)
        if not found:
            continue
        try:
            if yaml.safe_load("- " + found.group(1)) == [item]:
                return re.split(r"[ \t]#", found.group(1), maxsplit=1)[0].strip()
        except yaml.YAMLError:
            continue
    if isinstance(item, dict):
        return "; ".join(f"{k}: {v}" for k, v in item.items())
    return str(item)


def _kind(value):
    """What a value is, in the words a person filling in the file uses."""
    return {
        dict: "a mapping",
        list: "a list",
        bool: "true or false",
        int: "a number",
        float: "a number",
        str: "text",
    }.get(type(value), "a date or other value")


def _quoted(text):
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


# description may be a list of lines, which a run sends as written.
_TEXT_FIELDS = ("task_id", "task_name")
_LIST_OF_TEXT = ("inputs",)


def _shape(task, name):
    """(errors, warnings) for fields of the wrong kind, before any check reads them."""
    errors, warnings = [], []

    kind = _kind

    description = task.get("description")
    if description is not None and not (
        isinstance(description, (str, int, float))
        or (isinstance(description, list) and all(isinstance(d, str) for d in description))
    ):
        errors.append(
            f"{name}: description should be text, or a list of lines of "
            f"text, not {_kind(description)}"
        )
    for field in _TEXT_FIELDS:
        value = task.get(field)
        if isinstance(value, (dict, list)):
            errors.append(f"{name}: {field} should be one line of text, not {kind(value)}")
    requirements = task.get("requirements")
    if isinstance(requirements, str):
        # One string is a fine way to write one requirement. The restatement
        # checks read requirements item by item, and on a string that meant
        # letter by letter, so they found nothing.
        task["requirements"] = [requirements]
    elif requirements is not None and not isinstance(requirements, list):
        errors.append(f"{name}: requirements should be a list, not {kind(requirements)}")
    elif isinstance(requirements, list):
        bad = [i for i, r in enumerate(requirements, 1) if not isinstance(r, str)]
        if bad:
            value = requirements[bad[0] - 1]
            errors.append(
                f"{name}: requirement {bad[0]} is empty"
                if value is None
                else f"{name}: requirement {bad[0]} is {kind(value)}, not a "
                f"sentence. Put it in quotes if it has a colon in it"
            )
    for field in _LIST_OF_TEXT:
        value = task.get(field)
        if value is None:
            continue
        if isinstance(value, str):
            errors.append(
                f"{name}: {field} should be a list, one `- ` item per "
                f"file:\n  {field}:\n    - {value}"
            )
        elif not isinstance(value, list):
            errors.append(f"{name}: {field} should be a list of file paths, not {kind(value)}")
        elif any(not isinstance(v, str) or not v.strip() for v in value):
            errors.append(f"{name}: every item under {field} should be a file path")
    criteria = task.get("acceptance_criteria")
    if criteria is not None and not isinstance(criteria, (list, str)):
        errors.append(f"{name}: acceptance_criteria should be a list, not {kind(criteria)}")
    interface = task.get("interface")
    if interface is not None and not isinstance(interface, dict):
        errors.append(
            f"{name}: interface should be a mapping, such as\n  interface:\n"
            f"    integration_functions:\n      - f(x)\n  not {kind(interface)}"
        )
    elif isinstance(interface, dict):
        functions = interface.get("integration_functions")
        if isinstance(functions, str):
            interface["integration_functions"] = [functions]
        elif isinstance(functions, list) and any(isinstance(f, dict) for f in functions):
            # `- fee(amount: int) -> float`: the colon and space make it a
            # mapping, and 0.6.2 let it through as one.
            bad = next(f for f in functions if isinstance(f, dict))
            shown = "; ".join(f"{k}: {v}" for k, v in bad.items())
            errors.append(
                f"{name}: an interface signature has a colon and a space "
                f"in it, so YAML reads it as a mapping. Put it in quotes:  "
                f"- {_quoted(shown)}"
            )
        elif functions is not None and not (
            isinstance(functions, list) and all(isinstance(f, str) for f in functions)
        ):
            errors.append(
                f"{name}: interface.integration_functions should be a "
                f"list of signatures, such as  - f(x)"
            )
        entry = interface.get("system_entrypoint")
        if entry is not None and not isinstance(entry, str):
            errors.append(
                f"{name}: interface.system_entrypoint should be one line of text, not {kind(entry)}"
            )
    seed = task.get("seed")
    if isinstance(seed, dict):
        for key in ("implementation", "tests"):
            value = seed.get(key)
            if value is not None and not isinstance(value, str):
                errors.append(f"{name}: seed.{key} should be a file path, not {kind(value)}")
    return errors, warnings


def check_task(path):
    """
    Returns (errors, warnings) for one task file. Errors mean a run cannot
    work; warnings mean it will work and probably measure less than you think.
    """
    errors, warnings = [], []
    name = os.path.basename(path)

    from qikly.score_questions import DROPPED, expand_answers

    unread = []
    try:
        # As a run reads it (agent_interface._read_task): UTF-8 with or
        # without a BOM, else the local encoding. Plain UTF-8 here crashed on
        # a file Notepad saved, and a BOM hid the acceptance_criteria key.
        with open(path, "rb") as handle:
            data = handle.read()
        # Four-byte marks first: UTF-32 little-endian starts with the
        # UTF-16 little-endian mark, so checking UTF-16 first names it
        # wrong, and UTF-32 big-endian is not caught at all.
        if data.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
            return [f"{name}: is saved as UTF-32, which a run cannot read. Save it as UTF-8"], []
        if data.startswith((b"\xff\xfe", b"\xfe\xff")):
            return [
                f'{name}: is saved as UTF-16 (Notepad calls it "Unicode"), '
                f"which a run cannot read. Save it as UTF-8"
            ], []
        else:
            try:
                raw = data.decode("utf-8-sig")
            except UnicodeDecodeError:
                import locale

                raw = data.decode(locale.getpreferredencoding(False), errors="replace")
        raw = raw.replace("\r\n", "\n")
        # Read as both agents read it: a short answer, `2` or `keep`, as the
        # criterion it stands for, and one written without quotes as text.
        written = raw
        raw, expanded, unread = expand_answers(raw, keep_dropped=True)
        # Answered "doesn't matter": decided, so gone from the criteria, and
        # never counted as a TODO left or as a missing bar.
        decided = sum(1 for _, criterion in expanded if criterion is None)
        task = yaml.safe_load(raw)
        # Items answered "doesn't matter" were kept, as DROPPED, to hold their
        # place: every message names an item by its position in the file, as
        # expand_answers does. They are removed from the criteria themselves.
        file_position = None
        if isinstance(task, dict) and isinstance(task.get("acceptance_criteria"), list):
            listed = task["acceptance_criteria"]
            file_position = [n for n, c in enumerate(listed, 1) if c != DROPPED]
            if decided:
                task["acceptance_criteria"] = [c for c in listed if c != DROPPED] or None
    except OSError as exc:
        return [f"{name}: cannot be read: {exc}"], []
    except yaml.YAMLError as exc:
        return [f"{name}: is not valid YAML: {_yaml_problem(exc, written)}"], []

    if not isinstance(task, dict):
        if task is None:
            return [f"{name}: is empty. Start from  qikly --scaffold <your module>"], []
        return [
            f"{name}: should be a mapping of fields, such as  task_id: ..., not {_kind(task)}"
        ], []

    # A field of the wrong kind, `interface: text` or `inputs: 1.5`, ended
    # this check in a traceback from whichever later check met it first.
    shape_errors, shape_warnings = _shape(task, name)
    if shape_errors:
        return shape_errors + [f"{name}: {p}" for p in unread], shape_warnings
    warnings.extend(shape_warnings)

    for field in REQUIRED:
        if not task.get(field):
            errors.append(f"{name}: no {field}")
    errors.extend(f"{name}: {problem}" for problem in unread)

    declared = task.get("task_id")
    stem = os.path.splitext(name)[0]
    if declared and declared != stem:
        # Discovery uses the filename and the config carries the id. When they
        # disagree, --tasks names one thing and the run reports another.
        errors.append(f"{name}: task_id is {declared!r} but the file is {stem!r}")

    criteria = task.get("acceptance_criteria")
    if criteria is None and decided:
        errors.append(
            f'{name}: every question is answered "doesn\'t matter", so '
            f"a run would have nothing to test against. Pick a behaviour "
            f"for at least one"
        )
    elif criteria is None:
        warnings.append(
            f"{name}: no acceptance_criteria, so a run has no bar "
            f"to hold the code to. Add some, import them with "
            f"--criteria-from, or draft them with --generate-criteria"
        )
    elif isinstance(criteria, str):
        errors.append(
            f"{name}: acceptance_criteria is a single string. It has to "
            f"be a list, or the whole bar becomes one criterion"
        )
    elif not isinstance(criteria, list):
        errors.append(f"{name}: acceptance_criteria should be a list")
    else:
        for i, item in zip(file_position or range(1, len(criteria) + 1), criteria):
            if isinstance(item, dict):
                # `- f(100) returns: 0`: a sentence with a colon and a space,
                # which YAML reads as a mapping. It crashed this check, and a
                # run sent it on as "{'f(100) returns': 0}".
                keys = [str(k).strip().lower() for k in item]
                if len(item) == 1 and (
                    keys[0] in ("todo", "answer", "my answer") or keys[0].isdigit()
                ):
                    # `- TODO: 1`, `- Answer: 1`, `- 2: 5` under no question:
                    # quoting these, as the general advice says, would send
                    # "Answer: 1" to the tests or leave a TODO the run skips.
                    errors.append(
                        f"{name}: criterion {i} is {_as_written(written, item)!r}. "
                        f"Write the answer alone, in place of the whole TODO "
                        f"line: an option number such as  - 1  under a "
                        f"numbered question, or else a sentence in quotes"
                    )
                    continue
                shown = _as_written(written, item)
                errors.append(
                    f"{name}: criterion {i} has a colon and a space in it, so "
                    f"YAML reads it as a mapping, not a sentence. Put the whole "
                    f"sentence in quotes:  - {_quoted(shown)}"
                )
                continue
            if item is not None and not isinstance(item, str):
                continue  # a bare number or yes/no, reported once below
            if not item or not item.strip():
                errors.append(f"{name}: criterion {i} is empty")
                continue
            if not _CONCRETE.search(item):
                hit = next((w for w in _VAGUE if w in item.lower()), None)
                if hit:
                    warnings.append(
                        f"{name}: criterion {i} says {hit!r} without naming a "
                        f"value. A suite tests the boundary when the criterion "
                        f"names the boundary"
                    )

    # Which criteria the data cannot reach. Free, and the same question
    # `--propose-fixtures` answers with a model call: that one proposes the
    # rows, this one only says which criteria are currently unmeasurable.
    from qikly.fixture_reach import describe as _unreachable
    from qikly.criteria import PENDING, decisions, describe, items

    try:
        rows = items(written)
    except RuntimeError as exc:
        return errors + [f"{name}: {exc}"], warnings
    groups = decisions(rows)
    if any(groups.get(key) for key in PENDING):
        warnings.extend(f"{name}: {line}" for line in describe(groups))
        if not groups["eligible"]:
            errors.append(f"{name}: no eligible criteria. Review a CHECK answer first.")
    reached = dict(task, acceptance_criteria=[row.value for row in rows if row.number])
    for line in _unreachable(reached, name, _readable_input):
        warnings.append(Note(line, group=("unreachable", line.split("criterion: ")[-1])))

    leftover = [
        field
        for field in ("task_name", "description", "interface", "requirements")
        if task.get(field) is not None and _TODO.search(str(task.get(field)))
    ]
    if leftover:
        warnings.append(
            f"{name}: still has TODO placeholders in {', '.join(leftover)}. "
            f"A run sends them to the agents as written, so replace them first"
        )
    # A criterion left as TODO is a question someone skipped: a run leaves
    # it out, so it is counted, not refused. With none answered there is
    # nothing to test against, which is worth stopping for before a paid run.
    from qikly.score_questions import is_todo

    all_criteria = [c for c in (task.get("acceptance_criteria") or []) if isinstance(c, str)]
    # An answer that could not be read is also turned into a TODO, so the run
    # skips it, but it already has its own error above: counted here too, it
    # was reported as a TODO "still left" that the person never wrote.
    skipped = sum(1 for c in all_criteria if is_todo(c) and " could not be read: " not in c)
    all_criteria = [c for c in all_criteria if not (is_todo(c) and " could not be read: " in c)]
    if skipped and skipped == len(all_criteria):
        # Counted as the file numbers them: an item answered "doesn't matter"
        # is still one of its items, answered, but has nothing to test.
        errors.append(
            f"{name}: none of its {skipped + decided} acceptance criteria is "
            f"answered with something to test"
            if decided
            else f"{name}: none of its {skipped} acceptance criteria is answered yet"
        )
        errors[-1] += (
            ", so a run would have nothing to test against. Write an "
            "answer in place of at least one TODO"
        )
    elif skipped and not any(groups.get(key) for key in PENDING):
        total = len(all_criteria) + decided
        warnings.append(
            Note(
                f"{name}: {total - skipped} of its "
                f"{total} acceptance criteria are answered; a run skips "
                f"the {skipped} still left as TODO",
                group=("skipped-todo", name),
            )
        )
    if decided and all_criteria:
        warnings.append(
            Note(
                f"{name}: {decided} question{'s' if decided != 1 else ''} answered "
                f'"doesn\'t matter": no test is written for '
                f"{'them' if decided != 1 else 'it'}",
                group=("doesnt-matter", name),
            )
        )

    for relative in task.get("inputs") or []:
        if not _input_exists(relative):
            errors.append(f"{name}: input file not found: {relative}")
        elif _header_only(_readable_input(relative)):
            # `--scaffold` writes the header for code called with values and
            # leaves the rows to you. Without this, skipping that step passed
            # with no warning at all, and the reachability check is silent on
            # a file with no rows, so nothing else would have said so either.
            warnings.append(
                f"{name}: {relative} has only its header line. Add a few rows "
                f"of example values below it, including the values your "
                f"acceptance criteria name"
            )

    # The suffix says "test the code I already have" and the seed block is
    # what makes that true. Without it the run writes a fresh implementation
    # and tests that instead, which passes, and reads as a statement about
    # the user's module when it is a statement about code qikly just wrote.
    # Quiet failures that do something plausible are worse than loud ones.
    task_id = str(task.get("task_id") or os.path.splitext(name)[0])
    seed = task.get("seed") or {}
    if not isinstance(seed, dict):
        # The orchestrator raises on this at load time. Saying it here is the
        # whole point of a check that runs before anything is spent, and it
        # names the task rather than ending the command with a traceback.
        errors.append(
            f"{name}: `seed:` must be a mapping with optional "
            f"`implementation:` and `tests:` keys, got {type(seed).__name__}"
        )
        seed = {}
    if task_id.endswith("_VERIFY") and not seed.get("implementation"):
        warnings.append(
            Note(
                f"{name}: the name says this tests code you already have, but "
                f"there is no seed.implementation, so a run will write a new "
                f"implementation from the requirements and test that instead. "
                f"Add `seed:` with `implementation:` pointing at your module, or "
                f"rename the task if you meant to generate one.",
                group=("verify-without-seed", task_id),
            )
        )

    # A requirement that restates a criterion hands that criterion to the
    # coding agent, which reads requirements and must never read criteria. It
    # is the easiest leak in the whole system to create by accident: paste a
    # paragraph from the feature page into requirements and the page usually
    # restates its own criteria just above them. A warning rather than an
    # error, because the overlap measure is blunt and a false positive must
    # not stop a run, but it is worth saying loudly every time.
    from qikly.from_doc import restated
    from qikly.score_questions import is_todo

    # A TODO left in place is no criterion, and its "TODO: your answer to the
    # question above" matched the template's own advice on replacing TODOs.
    # A bare number or a yes/no is none either: YAML reads `- 1` as 1.
    answered = [
        c for c in (task.get("acceptance_criteria") or []) if isinstance(c, str) and not is_todo(c)
    ]
    for n, c in zip(
        file_position or range(1, len(task.get("acceptance_criteria") or []) + 1),
        task.get("acceptance_criteria") or [],
    ):
        if c is not None and not isinstance(c, (str, dict)):
            number_like = isinstance(c, (int, float)) and not isinstance(c, bool)
            if not number_like:
                hint = ""
            elif "#?" in written:
                # The questions are there, so the number is not under one:
                # typed below the TODO line instead of over it, or on the
                # line after a bare dash.
                hint = (
                    ". If it answers a numbered question, type it in place "
                    "of that question's TODO line, on the same line as "
                    "the dash"
                )
            else:
                hint = (
                    ". If it answers a numbered question, the #? lines "
                    "above it are gone, and they are what say which "
                    "option a number means"
                )
            errors.append(
                f"{name}: criterion {n} is {_as_written(written, c)}, "
                f"not a sentence. Write it as one that names a value, "
                f"in quotes if it has a colon in it{hint}"
            )
    for req, crit, score in restated(task.get("requirements"), answered):
        warnings.append(
            Note(
                f"{name}: a requirement restates a criterion ({int(score * 100)}% "
                f"of its words). The coding agent reads requirements and never "
                f"reads criteria, so this hands it the answer key. "
                f"requirement: {req[:60]!r} criterion: {crit[:60]!r}",
                group=("restated", crit),
            )
        )

    # The same question asked of everything else the coding agent reads.
    #
    # `requirements` is the field people paste into, so it gets its own check
    # above. But the handover is the whole file minus the criteria block, and a
    # comment is prose nobody reviews as input: it reads as a note to the next
    # maintainer while going to the agent word for word. ADAS_HEADWAY's header
    # comment explained that a certain boundary was settled only in the
    # criteria, and then said which way it was settled.
    try:
        outside = _restated_outside_requirements(raw, task)
    except RuntimeError as exc:
        # The handover's own guard: a criterion would still reach the coding
        # agent after the block is removed, as one pasted word for word into
        # requirements does. A run refuses with this message, so say it here,
        # rather than end the check in a traceback.
        # Said only when nothing above already explains it: a bare `- 1` or a
        # mapping criterion has its own error, and this one, quoting the same
        # criterion, came second and read as a different problem.
        quoted = re.search(r"starting with (['\"])(.*?)\1", str(exc))
        explained = quoted and any(
            f"{name}: criterion " in e and quoted.group(2) in e for e in errors
        )
        if not explained:
            errors.append(f"{name}: {exc}")
        outside = []
    for line, crit, score in outside:
        warnings.append(
            Note(
                f"{name}: a comment or description restates a criterion "
                f"({int(score * 100)}% of its words). Everything in this file "
                f"except the acceptance_criteria block goes to the coding agent, "
                f"comments included, so a note explaining the answer is the "
                f"answer. line: {line[:60]!r} criterion: {crit[:60]!r}",
                group=("restated-comment", crit),
            )
        )

    return errors, warnings


def _restated_outside_requirements(raw, task, threshold=0.6):
    """
    Lines the coding agent reads, other than `requirements`, that restate a
    criterion. Returns (line, criterion, score) triples.
    """
    from qikly.agent_api.agent_interface import without_acceptance_criteria
    from qikly.from_doc import common_vocabulary, overlap

    from qikly.score_questions import is_todo

    criteria = [
        c for c in (task.get("acceptance_criteria") or []) if isinstance(c, str) and not is_todo(c)
    ]
    if not criteria:
        return []

    requirement_text = {str(r).strip() for r in (task.get("requirements") or [])}
    handed_over = without_acceptance_criteria(raw)
    # The interface's own signatures are facts about the code, written by
    # --scaffold. A criterion phrased as a call, as an answer to a question
    # in the task file is ("delivery_days('DE') returns 10"), shares every word of one, and
    # the warning then told a first-time user they had leaked the answers.
    interface = task.get("interface") or {}
    declared = list(interface.get("integration_functions") or []) + [
        interface.get("system_entrypoint") or ""
    ]
    signatures = {str(s).split("#")[0].strip() for s in declared if s}

    lines = []
    for line in handed_over.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            stripped = stripped.lstrip("#").strip()
        elif stripped.startswith("- "):
            stripped = stripped[2:].strip().strip('"')
        elif stripped.startswith("system_entrypoint:"):
            stripped = stripped[len("system_entrypoint:") :].strip().strip('"')
        if stripped.split("#")[0].strip().strip('"') in signatures:
            continue
        # Short lines carry no signal, and a line that IS a requirement is the
        # other check's business: reporting it twice trains people to skim both.
        if len(stripped) < 30 or stripped in requirement_text:
            continue
        if any(stripped in req for req in requirement_text):
            continue
        lines.append(stripped)

    common = common_vocabulary(criteria)
    found = []
    for line in lines:
        for crit in criteria:
            score = overlap(line, crit, common=common)
            if score >= threshold:
                found.append((line, crit, round(score, 2)))
    return found


def check_all(task_ids=None):
    """Every discoverable task, or the named ones."""
    from qikly.agent_api.agent_interface import task_config_path
    from qikly.orchestrator.orchestrator import discover_task_ids

    results = {}
    for task_id in task_ids or discover_task_ids():
        try:
            path = task_config_path(task_id)
        except Exception as exc:
            results[task_id] = ([f"{task_id}: no task file found: {exc}"], [])
            continue
        results[task_id] = check_task(path)
    return results


# One finding repeated across this many tasks is a fact about the task set, not
# about any one file. Printing it once per file buries the findings that are.
_COLLAPSE_AT = 3


def _repeated(results):
    """Which warning groups appear across enough tasks to print once."""
    tasks = {}
    for task_id in results:
        for note in results[task_id][1]:
            group = getattr(note, "group", None)
            if group is not None:
                tasks.setdefault(group, set()).add(task_id)
    return {g: sorted(t) for g, t in tasks.items() if len(t) >= _COLLAPSE_AT}


def render(results):
    lines, errors, warnings = [], 0, 0
    repeated = _repeated(results)
    collapsed, shown = 0, set()
    for task_id in sorted(results):
        problems, notes = results[task_id]
        errors += len(problems)
        warnings += len(notes)
        if not problems and not notes:
            lines.append(f"  ok      {task_id}")
        for item in problems:
            lines.append(f"  ERROR   {item}")
        for item in notes:
            group = getattr(item, "group", None)
            if group in repeated:
                collapsed += 1
                if group in shown:
                    continue
                shown.add(group)
                where = ", ".join(repeated[group])
                # Drop the leading "<file>: ", the one part that is not shared.
                body = str(item).split(": ", 1)[-1]
                lines.append(f"  warn    {len(repeated[group])} tasks: {body}")
                lines.append(f"          in: {where}")
                continue
            lines.append(f"  warn    {item}")
    lines.append("")
    summary = f"{len(results)} task(s): {errors} error(s), {warnings} warning(s)"
    if collapsed:
        summary += (
            f", of which {collapsed} were {len(repeated)} finding(s) "
            f"repeated across tasks and are shown once each"
        )
    summary += ". No model was called and nothing was spent."
    lines.append(summary)
    return "\n".join(lines), errors
