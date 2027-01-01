#!/usr/bin/env python3
r"""Prepare a private disclosure without uploading the report or sending mail.

    python tools/disclosure_kit.py check OWNER/REPO --files src/store.py
    python tools/disclosure_kit.py scrub report.md > reviewed.md
    python tools/disclosure_kit.py email --to a@example.org --cc b@example.org \
        --subject "Private report" --body reviewed.md --attach results.txt

Only check uses the network. It sends repository and file names to GitHub.
Owners come from the default branch. Verify recipients against the policy.
Scrub is a first pass. Review the result for other secrets and local details,
and check that the evidence and any required AI disclosure are intact.
"""

import argparse
import base64
import json
import re
import shutil
import subprocess
import sys
import tempfile
from fnmatch import fnmatchcase
from functools import lru_cache
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

API = "https://api.github.com/"


def github(endpoint, *, optional=False):
    """Return JSON and the next page. Only a missing optional file means absence."""
    if shutil.which("gh"):
        result = subprocess.run(
            ["gh", "api", "--hostname", "github.com", "--include", endpoint],
            capture_output=True,
            encoding="utf-8",
            timeout=30,
        )
        headers, _, body = result.stdout.partition("\n\n")
        if result.returncode:
            if optional and re.match(r"HTTP/\S+ 404\b", headers):
                return None, None
            raise OSError(result.stderr.strip() or f"gh api failed for {endpoint}")
    else:
        try:
            with urlopen(API + endpoint, timeout=30) as response:
                headers = response.headers.get("Link", "")
                body = response.read()
        except HTTPError as error:
            if optional and error.code == 404:
                return None, None
            raise
    # Advisory pages use opaque cursors supplied by GitHub.
    link = re.search(r'<([^>]+)>;\s*rel="next"', headers)
    if link and not link[1].startswith(API):
        raise ValueError("Unexpected GitHub pagination URL")
    return json.loads(body), link[1].removeprefix(API) if link else None


def repository_file(repo, name):
    for folder in (".github/", "", "docs/"):
        data, _ = github(f"repos/{repo}/contents/{folder}{name}", optional=True)
        if isinstance(data, dict) and data["type"] == "file":
            return data
    return None


def matches(pattern, path):
    """Match path components so docs/* stops at one level and docs/** does not."""
    directory = pattern.endswith("/")
    parts = pattern.strip("/").split("/")
    names = path.split("/")
    if "/" not in pattern.rstrip("/"):
        return any(fnmatchcase(name, parts[0]) for name in (names[:-1] if directory else names))

    @lru_cache(None)
    def match(i, j):
        if i == len(parts):
            return j < len(names) if directory else j == len(names)
        if j == len(names):
            return False
        if parts[i] == "**":
            return i + 1 == len(parts) or match(i + 1, j) or match(i, j + 1)
        return fnmatchcase(names[j], parts[i]) and match(i + 1, j + 1)

    return match(0, 0)


def owners(text, path):
    for line in reversed(text.splitlines()):
        fields = re.split(r"(?<!\\)\s+", line.partition("#")[0].strip())
        pattern = fields[0].replace("\\ ", " ")
        if not pattern or pattern.startswith("!") or "[" in pattern:
            continue
        if matches(pattern, path):
            return fields[1:]
    return []


def check(repo, files):
    root = f"repos/{repo}"
    reporting, _ = github(f"{root}/private-vulnerability-reporting")
    policy = repository_file(repo, "SECURITY.md")
    page = f"{root}/security-advisories?state=published&per_page=100"
    count = 0
    while page:
        advisories, page = github(page)
        count += len(advisories)
    print(f"security_md: {policy['path'] if policy else 'none'}")
    print(f"private_vulnerability_reporting: {'enabled' if reporting['enabled'] else 'disabled'}")
    print(f"published_advisories: {count}")
    if not files:
        return
    data = repository_file(repo, "CODEOWNERS")
    rules = ""
    if data:
        if data["encoding"] != "base64":
            raise ValueError("Cannot read CODEOWNERS from the contents API")
        rules = base64.b64decode(data["content"]).decode("utf-8")
    for path in files:
        query = urlencode({"path": path, "per_page": 5})
        commits, _ = github(f"{root}/commits?{query}")
        names = []
        for commit in commits:
            login = (commit["author"] or {}).get("login")
            name = f"@{login}" if login else commit["commit"]["author"]["name"]
            names.append(" ".join(name.split()))
        print(f"owners[{path}]: {' '.join(owners(rules, path)) or 'none'}")
        print(f"recent_authors[{path}]: {', '.join(dict.fromkeys(names)) or 'none'}")


PRIVATE_KEY = re.compile(
    r"-----BEGIN ((?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?)-----"
    # A pasted excerpt may stop before the footer. Keep any prose after the encoded lines.
    r"(?:.*?-----END \1-----|(?:\r?\n[ \t]*[A-Za-z0-9+/=]+[ \t]*(?=\r?$))*)",
    re.DOTALL | re.MULTILINE,
)
# Keep calls and lookups such as token = headers.get("X-Token") intact.
CREDENTIAL = re.compile(
    r"""(?P<label>\b(?:bearer|authorization:[ \t]*(?:basic|token))[ \t]+|"""
    r"""\b(?:(?:[\w-]+[_-])?(?:token|api[_-]?key|password)|[\w-]*secret|[\w-]+_key)["']?[ \t]*"""
    r"""(?:(?::[ \t]*[\w.]+[ \t]*)?=(?!=)|:)[ \t]*)"""
    r"""(?!bearer[ \t])(?:(?P<quote>["'\x60])(?:\\[^\r\n]|(?!(?P=quote))[^\\\r\n])*(?P=quote)"""
    r"""|(?P<bare>(?![\w.]+[ \t]*[(\[])[^\s&<>"'\x60,;]+(?<![.)])))"""
    r"""|\b(?:(?:gh[pousr]_|github_pat_|sk-)[\w-]{12,}|(?:AKIA|ASIA)[A-Z0-9]{16}\b|xox[bp]-[\w-]+)""",
    re.IGNORECASE,
)
EMAIL = re.compile(
    r"(?<![\w.+%-])(?!git@[\w.-]+:\S+\.git\b)[\w.+%-]+@[\w.-]+\.[a-zA-Z]{2,}\b", re.IGNORECASE
)
HOME_USER = re.compile(
    r"(?<![\w/])((?:file://)?(?:/(?:home|Users|mnt/[a-z]/Users)/|/?[a-z]:[\\/]Users[\\/]))"
    r"[\w.-]+(?:(?: +[\w.-]+)+(?=[\\/]))?(?<!\.)",
    re.IGNORECASE,
)


def mask_credentials(text):
    count = 0

    def replace(match):
        nonlocal count
        label = match["label"] or ""
        bare = match["bare"]
        if bare:
            # Keep prose like "reset token: expired" and references like config.secret.
            if label.rstrip().endswith(":") and bare.isalpha() and len(bare) < 16:
                return match[0]
            if (
                label.rstrip().endswith("=")
                and "." in bare
                and all(part.isidentifier() and len(part) < 32 for part in bare.split("."))
            ):
                return match[0]
        quote = match["quote"] or ""
        count += 1
        return f"{label}{quote}<credential>{quote}"

    return CREDENTIAL.sub(replace, text), count


def scrub(path, in_place):
    original = path.read_bytes().decode("utf-8")
    cleaned, keys = PRIVATE_KEY.subn("<credential>", original)
    cleaned, credentials = mask_credentials(cleaned)
    cleaned, emails = EMAIL.subn("<email>", cleaned)
    cleaned, paths = HOME_USER.subn(r"\1<user>", cleaned)
    if not in_place:
        sys.stdout.buffer.write(cleaned.encode("utf-8"))
    elif cleaned != original:
        if path.is_symlink():
            raise ValueError(f"Will not replace a symlink: {path}")
        with tempfile.TemporaryDirectory(dir=path.parent) as folder:
            temp = Path(folder) / path.name
            temp.write_bytes(cleaned.encode("utf-8"))
            shutil.copymode(path, temp)
            temp.replace(path)
    print(
        f"{path.name}: credentials={credentials + keys}, emails={emails}, local paths={paths}",
        file=sys.stderr,
    )


def single_line(value):
    if not value.strip() or not value.isprintable():
        raise argparse.ArgumentTypeError("expected one non-empty line")
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    lookup = commands.add_parser("check", help="check GitHub disclosure options")
    lookup.add_argument("repo", metavar="OWNER/REPO")
    lookup.add_argument(
        "--files",
        nargs="+",
        type=single_line,
        default=[],
        help="show owners and authors of the last five commits per file",
    )
    edit = commands.add_parser(
        "scrub",
        allow_abbrev=False,
        help="preview redactions on stdout",
        description=(
            "Mask common credentials, email addresses and home directory usernames in UTF-8 text. "
            "Short words after colons and dotted code references can remain visible. "
            "Review the preview for missed secrets and changes to evidence before sharing."
        ),
    )
    edit.add_argument("files", type=Path, nargs="+")
    edit.add_argument("--in-place", action="store_true", help="replace the source files")
    mail = commands.add_parser("email", help="print the reviewed draft without sending")
    mail.add_argument("--to", required=True, type=single_line)
    mail.add_argument("--cc", type=single_line)
    mail.add_argument("--subject", required=True, type=single_line)
    mail.add_argument("--body", type=Path, required=True)
    mail.add_argument(
        "--attach",
        nargs="+",
        default=[],
        type=single_line,
        help="list filenames only, without embedding contents",
    )
    args = parser.parse_args(argv)
    try:
        if args.command == "check":
            if not re.fullmatch(r"[A-Za-z0-9-]+/(?!\.{1,2}$)[A-Za-z0-9_.-]+", args.repo):
                parser.error("expected OWNER/REPO")
            check(args.repo, args.files)
        elif args.command == "scrub":
            for path in args.files:
                scrub(path, args.in_place)
        else:
            body = args.body.read_text(encoding="utf-8")
            attachments = ", ".join(Path(item).name for item in args.attach) or "none"
            print(f"To: {args.to}")
            if args.cc:
                print(f"Cc: {args.cc}")
            print(f"Subject: {args.subject}\n")
            print(body, end="" if body.endswith("\n") else "\n")
            print(f"\nAttachments: {attachments}")
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(f"disclosure_kit: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
