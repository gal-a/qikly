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
- not when QIKLY_NO_LINKS is set.
It prints to stderr, once, and never changes an exit code.
"""

import atexit
import os
import sys

OFF_ENV = "QIKLY_NO_LINKS"
CHILD_ENV = "QIKLY_NO_VERSION_CHECK"
BASE = "https://qikly.com/"
CI_VARS = ("CI", "GITHUB_ACTIONS", "BUILD_NUMBER", "TF_BUILD")

_SHOWN = False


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
    print(line, file=stream)
    return line


def register(stage):
    if stage:
        atexit.register(announce, stage)
