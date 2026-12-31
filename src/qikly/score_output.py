"""
`--score --json`: the score as data, with a pull request comment ready to post.

The comment is built here, not in a workflow file, so it is tested with the
rest of qikly and a workflow only has to post it.
"""

import json
import os
import re

SCHEMA = 1
MARKER = "<!-- qikly-score -->"
SHOWN = 10  # questions in a comment; the report has the rest
COMMENT_LIMIT = 60000  # GitHub refuses a comment over 65536 characters
# A code span as markdown reads it: closed by a run of exactly as many
# backticks as opened it.
_SPAN = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)", re.S)


def measured(record):
    """Whether the run produced a verdict: faults scored, or none to score."""
    if record.get("nothing_changed"):
        return True
    result = record.get("result")
    if not result or not result.get("baseline"):
        return False
    # Extra results cannot rescue a built-in score whose every attempt failed.
    extra = result.get("extra") or {}
    return bool(
        result.get("total")
        or (not result.get("attempted") and (extra.get("caught") or extra.get("missed")))
    )


def over_limit(record, limit):
    result = record.get("result")
    return bool(
        limit is not None and result and result.get("baseline") and len(result["missed"]) > limit
    )


def _shown_path(path, here):
    try:
        relative = os.path.relpath(path, here)
    except ValueError:
        return path.replace("\\", "/")
    return (path if relative.startswith("..") else relative).replace("\\", "/")


def build(record, exit_code, since, limit, here, provenance=None):
    """The document `--json` prints, as a dict."""
    from qikly import __version__
    from qikly.score_questions import split_change, split_column

    result = record.get("result") or {}
    if record.get("nothing_changed"):
        status, reason = "nothing_changed", record["nothing_changed"]
    elif measured(record):
        status, reason = "scored", None
    else:
        status = "not_scored"
        reason = record.get("reason") or (
            "The tests did not finish in time on the untouched code."
            if result.get("baseline_timeout")
            else "The tests do not pass on the untouched code. Run them with pytest "
            "to see what fails."
            if result and not result.get("baseline")
            else "Every catch failed to repeat on a second run (a test failed once and then "
            "passed with the same change in), so none could be scored."
            if result
            and result.get("unstable")
            and not result.get("total")
            and not result.get("unrelated")
            else "Every planted fault ended in a pytest error that the change did not cause "
            "(exit codes %s), so none could be scored."
            % ", ".join(str(c) for c in sorted({u["exit_code"] for u in result["unrelated"]}))
            if result and result.get("unrelated")
            else "No fault could be planted and run. The log says why."
        )
    scored = status == "scored"
    misses = []
    for item in result.get("missed", []) if scored else []:
        change, line = split_change(item.get("change"))
        path = item.get("path")
        miss = {
            "file": _shown_path(path, here) if path else item.get("file"),
            "line": line,
            "change": change,
            "family": item.get("family"),
        }
        column, column_line = split_column(item.get("change"))
        if column:
            miss["column"] = column
            if column_line != line:
                miss["column_line"] = column_line
        if "coverage" in item:
            miss["coverage"] = item["coverage"]
        misses.append(miss)
    unstable_catches = []
    for item in result.get("unstable") or []:
        change, line = split_change(item.get("change"))
        path = item.get("path")
        catch = {
            "file": _shown_path(path, here) if path else item.get("file"),
            "line": line,
            "change": change,
            "family": item.get("family"),
            "test": item.get("test"),
        }
        column, column_line = split_column(item.get("change"))
        if column:
            catch["column"] = column
            if column_line != line:
                catch["column_line"] = column_line
        unstable_catches.append(catch)
    from qikly.mutation_score import per_file

    files = (
        [
            {"file": _shown_path(path, here), "planted": n, "caught": c, "missed": m}
            for _, n, c, m, path in per_file(result)
        ]
        if scored
        else []
    )
    questions = [
        {
            "file": _shown_path(q["path"], here) if q.get("path") else q.get("file"),
            "line": q.get("line"),
            "function": q.get("function"),
            "code": q.get("code"),
            "question": q.get("question"),
            "family": q.get("family"),
            "options": q.get("options"),
        }
        for q in (result.get("questions") or [] if scored else [])
    ]
    from qikly.mutation_score import bound_sentence, escape_rate, missed_share

    bound = missed_share(result) if scored else None
    if bound:
        bound["statement"] = bound_sentence(result)
    document = {
        "schema": SCHEMA,
        "qikly_version": __version__,
        "status": status,
        "reason": reason,
        "exit_code": exit_code,
        "target": result.get("task"),
        "changed_since": since,
        "commit": (provenance or {}).get("commit"),
        "base_commit": (provenance or {}).get("base"),
        "tests_changed": (provenance or {}).get("tests_changed"),
        "tests_deleted": (provenance or {}).get("tests_deleted"),
        "max_missed": limit,
        "failed_limits": record.get("failed_limits", []),
        "planted": (result.get("total", 0) + len(result.get("unstable") or [])) if scored else 0,
        "caught": len(result.get("caught", [])) if scored else 0,
        "missed": len(misses),
        "unscorable": result.get("unscorable", 0),
        "import_broken": result.get("import_broken", 0),
        "unstable": len(result.get("unstable") or []),
        "unstable_catches": unstable_catches,
        "recheck": bool(result.get("recheck")),
        "unrelated_failures": len(result.get("unrelated") or []),
        "unrelated_exit_codes": sorted({u["exit_code"] for u in result.get("unrelated") or []}),
        "kinds": list(result.get("kinds") or []) if scored else [],
        "timed_out": result.get("timed_out", 0),
        "caught_without_timeouts": (
            len(result.get("caught") or []) - result.get("timed_out", 0) if scored else None
        ),
        "possible": result.get("sites") if scored else None,
        "attempted": result.get("attempted") if scored else None,
        "baseline_tests": result.get("baseline_tests"),
        "pytest_addopts_set": result.get("pytest_addopts_set"),
        "skipped": (
            result.get("skipped", 0)
            if scored
            else record.get("skipped", 0)
            if status == "nothing_changed"
            else 0
        ),
        "files": files,
        "never_ran": [p.replace("\\", "/") for p in result.get("unreached", [])],
        "unverified": bool(result.get("unverified")),
        "missed_bound": bound,
        "escape_rate": escape_rate(result) if scored else None,
        "misses": misses,
        "questions": questions,
        "command": record.get("command"),
        "next": (result.get("questions_advice") or []) if scored else [],
        "report": (_shown_path(record["report"], here) if record.get("report") else None),
    }
    extra = result.get("extra") or record.get("extra")
    if extra:
        document["extra"] = extra
    if "required_extra_faults" in record:
        document["required_extra_faults"] = record["required_extra_faults"]
    if scored and result.get("coverage"):
        document["coverage"] = result["coverage"]
    document["comment"] = comment(document)
    return document


def dumps(record, exit_code, since, limit, here, provenance=None):
    return json.dumps(build(record, exit_code, since, limit, here, provenance), indent=2)


def _plain(text):
    """
    Text safe to post as a comment. It quotes the pull request's own code, so
    nothing in it may notify an @name or be read as HTML or a link.

    Code spans are written again by `_code`, and every other backtick and
    backslash is escaped, so markdown cannot pair them differently from here.
    """
    text = " ".join(str(text).split())
    out, at = [], 0
    for span in list(_SPAN.finditer(text)) + [None]:
        piece = text[at : span.start() if span else len(text)]
        for old, safe in (
            ("\\", "\\\\"),
            ("`", "\\`"),
            ("[", "\\["),
            ("<", "&lt;"),
            ("@", "@\u200b"),
        ):
            piece = piece.replace(old, safe)
        out.append(piece)
        if span:
            inside = span.group(2)
            if len(inside) > 2 and inside[0] == inside[-1] == " ":
                inside = inside[1:-1]
            out.append(_code(inside))
            at = span.end()
    return "".join(out)


def _code(text):
    """`text` as inline code, whatever backticks it holds."""
    text = " ".join(str(text).split()) or " "
    fence = "`"
    while fence in text:
        fence += "`"
    pad = " " if text.startswith("`") or text.endswith("`") else ""
    return fence + pad + text + pad + fence


def _count(n, word):
    return f"{n} {word}{'' if n == 1 else 's'}"


def _first_shown(questions):
    """
    The questions a comment shows when there are more than fit. Faults that
    disable a check, swallow an error or drop a normalising call come first. In
    a judged sample of the misses qikly reported (79 of them, read by Opus
    agents without running anything), 1 of 10 of those was a change no test
    could catch, against 20 of the other 69. That is a small sample and not
    a significant difference, so this is a heuristic: the report keeps every
    question, and the ones shown stay in file order.
    """
    if len(questions) <= SHOWN:
        return questions
    chosen = sorted(questions, key=lambda q: q.get("family") != "validation")[:SHOWN]
    keep = {id(q) for q in chosen}
    return [q for q in questions if id(q) in keep]


def _sample_lines(document):
    """A line saying this was a sample, when more faults were possible."""
    planted, possible = document.get("attempted") or 0, document.get("possible") or 0
    left_out = document.get("skipped") or 0
    out = []
    if (document.get("missed_bound") or {}).get("statement"):
        # It names a file and a ref from the pull request, so it is escaped
        # like every other line that quotes the pull request.
        out += ["", _plain(document["missed_bound"]["statement"])]
    if document.get("kinds"):
        out += [
            "",
            f"Extra kinds of fault were planted ({', '.join(document['kinds'])}), so this score is not "
            f"comparable with one taken without `--score-kinds`.",
        ]
    broke = document.get("import_broken") or 0
    if broke:
        out += [
            "",
            f"{broke} of the caught {'fault' if broke == 1 else 'faults'} broke the import, "
            f"so pytest could not collect the tests: counted as caught, but no test "
            f"assertion noticed {'it' if broke == 1 else 'them'}.",
        ]
    stopped = document.get("unscorable") or 0
    if stopped and planted:
        out += [
            "",
            f"{stopped} of the {planted} planted faults could not be run, so they are in "
            f"neither count.",
        ]
    lost = document.get("unrelated_failures") or 0
    if lost:
        from qikly.mutation_score import unrelated_note

        out += ["", unrelated_note(lost, document.get("unrelated_exit_codes") or [])]
    shaky = document.get("unstable") or 0
    if shaky:
        from qikly.mutation_score import unstable_note

        out += ["", unstable_note(shaky)]
    if left_out:
        out += [
            "",
            f"{left_out} {'fault was' if left_out == 1 else 'faults were'} left out "
            f"because the code marks them to skip.",
        ]
    if planted and possible > planted:
        out += [
            "",
            f"A sample: {planted} of {possible} possible faults were planted. "
            f"{_code('--score-mutants ' + str(possible))} plants them all.",
        ]
    return out


def comment(document):
    """The pull request comment, as markdown."""
    since = document["changed_since"]
    where = f"on the lines changed since {_code(since)}" if since else "in the code scored"
    commit = document.get("commit")
    footer = [
        "",
        "<sub>[qikly](https://qikly.com) plants one small fault at a time "
        "and runs your tests. No model is called."
        + (
            f" Scored commit {_code(str(commit)[:7])}."
            if commit and document["status"] not in ("not_scored", "nothing_changed")
            else ""
        )
        # Not said when there is no score: the command exits 1 then, and
        # a check built on it fails.
        + (
            " Missed faults are advice here and fail nothing."
            if document["max_missed"] is None
            and not document.get("required_extra_faults")
            and document["status"] != "not_scored"
            else ""
        )
        + "</sub>",
    ]
    lines = [MARKER]
    fault = "built-in fault" if document.get("extra") else "planted fault"
    # Catches that did not repeat are in `planted` but in neither count; the
    # headline counts the faults that have a verdict, and a note says the rest.
    scored_count = document["planted"] - (document.get("unstable") or 0)
    if document["status"] == "nothing_changed":
        lines += ["### qikly: nothing to score", "", _plain(document["reason"])]
    elif document["status"] == "not_scored":
        reason = str(document["reason"])[:1500].replace("```", "'''")
        lines += ["### qikly: could not score", "", "```text", reason, "```"]
    elif not scored_count:
        lines += ["### qikly: no built-in faults planted"]
    elif not document["missed"]:
        change = "built-in fault" if document.get("extra") else "change planted"
        shaky = document.get("unstable") or 0
        if shaky:
            lines += [
                f"### qikly: the tests noticed {scored_count} of "
                f"{_count(document['planted'], fault)}, and missed none",
                "",
                "That says nothing about a rule the code does not implement.",
            ]
        else:
            lines += [
                f"### qikly: the tests noticed all {_count(scored_count, fault)}",
                "",
                f"Every {change} {where} made a test fail. That says "
                f"nothing about a rule the code does not implement.",
            ]
        lines += _sample_lines(document)
    else:
        lines += [
            f"### qikly: the tests missed {document['missed']} of {_count(scored_count, fault)}",
            "",
            f"Each was a small change {where} that the tests still passed. "
            f"Some cannot be caught by any test.",
        ]
        lines += _sample_lines(document)
        if document["questions"]:
            lines.append("")
            for q in _first_shown(document["questions"]):
                lines.append(f"- {_code(q['file'])}, line {q['line']}: {_plain(q['question'])}")
                if q.get("code"):
                    lines.append(f"  {_code(q['code'][:200])}")
            more = len(document["questions"]) - SHOWN
            if more > 0:
                lines.append(f"- and {_count(more, 'more question')} in the report")
        else:
            lines.append("")
            for item in document["misses"][:SHOWN]:
                where = f"line {item['line']}"
                if item.get("column"):
                    where += f", column {item['column']}"
                    if item.get("column_line"):
                        where += f" of line {item['column_line']}"
                lines.append(f"- {_code(item['file'])}, {where}: {_code(item['change'])}")
        if document["next"]:
            lines += ["", "**To turn the answers into tests,** on your own machine:", ""]
            if document["command"]:
                lines.append(f"1. Run the same score: {_code(document['command'])}")
            for number, step in enumerate(document["next"], 2 if document["command"] else 1):
                step = step[len("Next: ") :] if step.startswith("Next: ") else step
                lines.append(f"{number}. {_plain(step)}")
        if document["questions"]:
            from qikly.score_questions import BUG_CHECK

            lines += ["", BUG_CHECK]
    if document.get("extra"):
        from qikly.extra_faults import headline

        lines[2:2] = ["", headline(document["extra"])]
    if document.get("required_extra_faults"):
        confirmed = document.get("extra", {}).get("confirmed", 0)
        lines[2:2] = [
            "",
            f"Tests confirmed {confirmed} of {document['required_extra_faults']} required extra faults.",
        ]
    if document["status"] == "scored":
        # Near the top: the lists below quote names the pull request chose, and a cut takes the end.
        notes = []
        for key, sentence in (
            (
                "tests_changed",
                "This pull request also changes tests that were scored: {}. "
                "Faults were planted against those tests as the pull "
                "request leaves them.",
            ),
            ("tests_deleted", "This pull request also deletes tests: {}. They were not scored."),
        ):
            names = document.get(key) or []
            if names:
                shown = ", ".join(_code(p) for p in names[:5])
                if len(names) > 5:
                    shown += f" and {len(names) - 5} more"
                notes += ["", sentence.format(shown)]
        lines[4:4] = notes
    if document.get("pytest_addopts_set"):
        from qikly.mutation_score import PYTEST_ADDOPTS_NOTE

        lines[2:2] = ["", PYTEST_ADDOPTS_NOTE]
    if document["status"] == "scored" and document["never_ran"]:
        lines += [
            "",
            "The tests never ran "
            + ", ".join(_code(p) for p in document["never_ran"][:5])
            + ", so faults there could not be caught.",
        ]
    end = "\n".join(footer)
    # The footer says whether this can block a merge, so it is never cut off.
    return "\n".join(lines)[: COMMENT_LIMIT - len(end) - 1] + "\n" + end
