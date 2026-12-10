"""
A check for a newer release, run once per invocation. This is the one network
call this project makes that is not to your configured LLM provider.

Design constraints, in the order they mattered:

**It must never change how a run behaves.** Every failure path is silent. No
network, a proxy that refuses, DNS failure, a rate limit, malformed JSON: all
mean no message and nothing else. A tool that failed because it could not check
its own version would be worse than one that never checked.

**It must not be a channel.** It reads the public package index and the public
releases API, both of which users already understand as part of installing
software. It does not fetch arbitrary text from a server the maintainer
controls: a mechanism that prints whatever the maintainer decides later is a
different thing from a version check, and users are right to object to it.

**Once per invocation, not once per task.** Called from the CLI entry point, so
a sweep of ten tasks, or `run_all --repeat 10`, still checks once. Spawned child
processes inherit QIKLY_NO_VERSION_CHECK so they stay quiet. There is deliberately
no cache: a run costs real money in model calls and takes tens of seconds, so
one request with a short timeout is noise, and a cache file would add staleness
and a failure mode in exchange for saving something that costs nothing.

**One flag switches it off.** See NO_CHECK_ENV.
"""

import json
import os
import sys
import time
import urllib.request
from typing import IO, Any

from qikly import __version__

# Renaming the project changes these two lines and nothing else here.
DIST_NAME = "qikly"
GITHUB_REPO = "gal-a/qikly"

NO_CHECK_ENV = "QIKLY_NO_VERSION_CHECK"
TIMEOUT_SECONDS = 1.5  # a slow index must not visibly delay a run
TITLE_MAX = 64  # this line prints on every run; keep it one line


def _get_json(url: str) -> dict[str, Any]:
    req = urllib.request.Request(
        url, headers={"Accept": "application/json", "User-Agent": f"{DIST_NAME}/{__version__}"}
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
        return json.load(resp)


def _parse(version: object) -> tuple[int, ...]:
    """
    Compare release segments numerically, so 1.0.10 sorts above 1.0.9 where a
    string comparison would not. A non-numeric suffix (rc, dev, post) ends the
    parse rather than being interpreted: this only needs to answer "is there
    something newer", and treating a prerelease as newer would nag people who
    deliberately installed a stable version.
    """
    parts: list[int] = []
    for chunk in str(version).split("."):
        digits = ""
        for ch in chunk:
            if not ch.isdigit():
                break
            digits += ch
        if not digits:
            break
        parts.append(int(digits))
    return tuple(parts)


def _release_title() -> str | None:
    """The GitHub release name, or None. Cosmetic, so failure is fine."""
    try:
        data = _get_json(f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest")
        return ((data.get("name") or "").strip()) or None
    except Exception:
        return None


def check_for_update() -> str | None:
    """
    Print one line if a newer release exists. Returns the message printed, or
    None, so callers and tests can assert on it without capturing stdout.
    """
    if os.environ.get(NO_CHECK_ENV):
        return None

    try:
        latest = _get_json(f"https://pypi.org/pypi/{DIST_NAME}/json")["info"]["version"]
    except Exception:
        return None  # offline, blocked, unpublished, rate limited: say nothing

    if not latest or _parse(latest) <= _parse(__version__):
        return None

    # Only now is there something to announce, so only now is the second
    # request worth making.
    #
    # The title only earns its place if it says something the version has not.
    # Releases here are titled "v0.3.4", so the suffix rendered as
    # "qikly 0.3.4 is available + v0.3.4", repeating itself. A title that is
    # just the version, with or without the v, adds nothing and is dropped.
    title = _release_title()
    if title:
        # Releases are titled "v0.3.6: what changed in a phrase". Strip the
        # version prefix, which the sentence has already said, and keep the
        # phrase. A title that is only the version says nothing and is dropped.
        stripped = title.split(":", 1)[1].strip() if ":" in title else title
        if stripped.lstrip("vV").strip() == latest or not stripped:
            title = None
        else:
            # Capped, because this prints on every invocation and the title
            # comes from a remote API that could return anything.
            # Three dots rather than a Unicode ellipsis: this prints to a
            # Windows console, and that is where this project has already been
            # bitten once by a non-ASCII character.
            title = (
                stripped
                if len(stripped) <= TITLE_MAX
                else (stripped[: TITLE_MAX - 3].rstrip() + "...")
            )
    suffix = f" + {title}" if title else ""
    # `--upgrade` spelled out, because leaving it out is the failure people
    # actually have: `pip install qikly` on an existing install prints
    # "Requirement already satisfied" and changes nothing, so a reader can
    # follow this notice, run the obvious command, and stay exactly where they
    # were while believing otherwise. Naming the flag costs eleven characters
    # on a line that is already the only thing this tool says to somebody who
    # installed months ago.
    message = (
        f"{DIST_NAME} {latest} is available{suffix} "
        f"(you have {__version__}; upgrade with: "
        f"pip install --upgrade {DIST_NAME})"
    )
    print(message)
    global _ANNOUNCED
    _ANNOUNCED = message
    return message


# What the opening line said, so the closing one can repeat it without a second
# request. None when there was nothing to announce, which is the normal case.
_ANNOUNCED: str | None = None


# Below this many seconds, the opening line is still on screen and repeating
# it is noise. A first-time user ran `--validate`, which prints three lines and
# returns in under a second, and saw the same sentence twice four lines apart.
REPEAT_AFTER_SECONDS = 20.0

_STARTED = time.monotonic()


def repeat_notice(stream: IO[str] | None = None, elapsed: float | None = None) -> str | None:
    """
    Say it again at the end, because the beginning has scrolled off by then.

    A run prints for minutes and the notice is the first line of it, so by the
    time anyone is looking at the result the thing they were told is gone. This
    repeats the line already computed: no second network call, and nothing at
    all when the first line was not printed.

    **And nothing when the command was quick.** The reason to repeat is that
    the first line scrolled away, so a command that finishes in under
    REPEAT_AFTER_SECONDS has nothing to repeat: a first-time user ran
    `--validate` and saw the same sentence twice, four lines apart.

    To stderr, not stdout, and that is the whole reason this is safe to add.
    `--json` exists so a caller can parse stdout, and a trailing line appended
    after the JSON would break exactly the callers most likely to be reading
    it. Human-facing chatter belongs on stderr in this tool, which is the rule
    `--json` already follows.
    """
    if not _ANNOUNCED:
        return None
    if elapsed is None:
        elapsed = time.monotonic() - _STARTED
    if elapsed < REPEAT_AFTER_SECONDS:
        # Nothing has scrolled, so there is nothing to repeat.
        return None
    print(_ANNOUNCED, file=stream if stream is not None else sys.stderr)
    return _ANNOUNCED
