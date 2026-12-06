"""
One closing line with a link per stage, so the landing page can show how far people go.

The question this answers: does somebody run `--score` and stop, or go on to the steps that use a
model? qikly sends nothing home (see PRIVACY.md), so the only count available is a visit to the
project's own page. The link carries a `ref` for the stage that just ran, and the page's visit
counter shows the `ref`. A visit happens only if the person opens the link.

It is quiet where it would be noise or break something:

- not on a terminal (a pipe, a file, a CI log): stderr must stay clean for whatever reads it;
- not in CI, where nobody is reading;
- not when `--json` or `--criteria-from-docs` were asked for (same rule as the update notice);
- not when QIKLY_NO_VERSION_CHECK is set, which the tool's own child processes inherit so they stay
  quiet, so one run prints one line;
- not when QIKLY_NO_LINKS is set;
- not after a failure: only a run that ends with exit code 0 prints it.
It prints to stderr, once, and never changes an exit code. A run that other code calls in the same
process (a test, say) registers nothing when an off variable is already set.
"""

import os
import sys

OFF_ENV = "QIKLY_NO_LINKS"
CHILD_ENV = "QIKLY_NO_VERSION_CHECK"
BASE = "https://qikly.com/"
CI_VARS = ("CI", "GITHUB_ACTIONS", "BUILD_NUMBER", "TF_BUILD")

_SHOWN = False
_PENDING = None


def link(stage):
    return f"{BASE}?ref=cli-{stage}"


def message(stage):
    return f"Was this useful? {link(stage)} (just a link; qikly sends nothing)"


def _score_modifiers(args):
    """Which of the options that change what a score means were used, as a short tag suffix.

    Only a tag on a link, never sent anywhere: it lets the page's visit counter tell a plain
    `--score` from `--score-kinds`, `--score-exhaustive` or a pull request score.
    """
    out = ""
    if getattr(args, "score_kinds", None) is not None:
        out += "-kinds"
    if getattr(args, "score_exhaustive", None):
        out += "-exhaustive"
    if getattr(args, "changed_since", None):
        out += "-changed"
    return out


def stage_for(args):
    """The stage a run belongs to, or None for the commands that get no link."""
    if getattr(args, "criteria_from_docs", None) or getattr(args, "json", None):
        return None
    # Commands that take --tasks as their own option are not the tasks stage.
    for other in (
        "trends",
        "pr_comment",
        "check_criteria",
        "propose_fixtures",
        "demo",
        "compare_prompts",
    ):
        if getattr(args, other, None):
            return None
    if getattr(args, "bad_inputs", None) is not None:
        return "bad-inputs"
    if getattr(args, "scaffold", None):
        return "scaffold"
    if getattr(args, "score_code", None) or getattr(args, "score_suite", None):
        return "score" + _score_modifiers(args)
    if getattr(args, "tasks", None) and not getattr(args, "validate", None):
        return "tasks"
    return None


def should_show(stream=None, environ=None):
    environ = os.environ if environ is None else environ
    stream = sys.stderr if stream is None else stream
    if environ.get(OFF_ENV) or environ.get(CHILD_ENV):
        return False
    if any(environ.get(name) for name in CI_VARS):
        return False
    try:
        return bool(stream.isatty())
    except Exception:
        return False


def announce(stage, stream=None, environ=None):
    """Print the line once, if it belongs. Returns the line, or None."""
    global _SHOWN
    if _SHOWN or not stage:
        return None
    stream = sys.stderr if stream is None else stream
    if not should_show(stream, environ):
        return None
    _SHOWN = True
    line = message(stage)
    try:
        print(line, file=stream)
    except Exception:
        return None
    return line


def register(stage, environ=None):
    """Remember the stage; main() announces it when the run ends with exit code 0."""
    global _PENDING
    environ = os.environ if environ is None else environ
    if not stage or environ.get(OFF_ENV) or environ.get(CHILD_ENV):
        return
    _PENDING = stage


def finish(code):
    """Called with the exit code when a run ends. Prints the line only after success."""
    global _PENDING
    stage, _PENDING = _PENDING, None
    if stage and code in (None, 0, False):
        announce(stage)
