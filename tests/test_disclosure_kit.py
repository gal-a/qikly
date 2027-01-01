"""A missing policy is different from a failed lookup. Keep reports local in both cases."""

import base64
import importlib.util
import io
import json
import subprocess
from pathlib import Path
from urllib.error import HTTPError

import pytest


@pytest.fixture(scope="module")
def kit():
    path = Path(__file__).resolve().parents[1] / "tools" / "disclosure_kit.py"
    spec = importlib.util.spec_from_file_location("disclosure_kit", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_check_follows_advisory_cursor_and_looks_up_each_path(kit, monkeypatch, capsys):
    rules = b"* @general\n/src/ @org/core @lead # team\n"
    pages = {
        "private-vulnerability-reporting": {"enabled": True},
        "contents/docs/SECURITY.md": {"type": "file", "path": "docs/SECURITY.md"},
        "security-advisories?state=published&per_page=100": [{}, {}],
        "security-advisories?after=abc": [{}],
        "contents/.github/CODEOWNERS": {
            "type": "file",
            "content": base64.b64encode(rules).decode(),
            "encoding": "base64",
        },
        "commits?path=src%2Fa+%26+b.py&per_page=5": [
            {"committer": {"login": "ada"}},
            {"committer": {"login": "ada"}},
            {"committer": None, "commit": {"committer": {"name": "Kim"}}},
        ],
        "commits?path=README&per_page=5": [],
    }

    def gh(command, **kwargs):
        assert command[:-1] == ["gh", "api", "--hostname", "github.com", "--include"]
        endpoint = command[-1].removeprefix("repos/org/project/")
        assert endpoint != command[-1]
        if endpoint not in pages:
            assert endpoint in ("contents/.github/SECURITY.md", "contents/SECURITY.md")
            return subprocess.CompletedProcess(
                command, 1, "HTTP/2.0 404 Not Found\n\n{}", "missing"
            )
        headers = "HTTP/2.0 200 OK\n"
        if "published" in endpoint:
            headers += 'Link: <https://api.github.com/repos/org/project/security-advisories?after=abc>; rel="next"\n'
        return subprocess.CompletedProcess(command, 0, headers + "\n" + json.dumps(pages[endpoint]))

    monkeypatch.setattr(kit.shutil, "which", lambda name: "gh")
    monkeypatch.setattr(kit.subprocess, "run", gh)
    assert kit.main(["check", "org/project", "--files", "src/a & b.py", "README"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "security_md: docs/SECURITY.md",
        "private_vulnerability_reporting: enabled",
        "published_advisories: 3",
        "owners[src/a & b.py]: @org/core @lead",
        "recent_committers[src/a & b.py]: @ada, Kim",
        "owners[README]: @general",
        "recent_committers[README]: none",
    ]


def test_rest_without_gh_distinguishes_missing_files_from_denied_access(kit, monkeypatch, capsys):
    def request(url, timeout):
        assert url.startswith("https://api.github.com/repos/org/project/")
        if "/contents/" in url:
            raise HTTPError(url, 404, "missing", {}, None)
        response = io.BytesIO(b'{"enabled": false}' if url.endswith("reporting") else b"[]")
        response.headers = {}
        return response

    monkeypatch.setattr(kit.shutil, "which", lambda name: None)
    monkeypatch.setattr(kit, "urlopen", request)
    args = ["check", "org/project", "--files", "README"]
    assert kit.main(args) == 0
    assert capsys.readouterr().out.splitlines() == [
        "security_md: none",
        "private_vulnerability_reporting: disabled",
        "published_advisories: 0",
        "owners[README]: none",
        "recent_committers[README]: none",
    ]

    def denied(url, timeout):
        raise HTTPError(url, 403, "forbidden", {}, None)

    monkeypatch.setattr(kit, "urlopen", denied)
    assert kit.main(args) == 1
    output = capsys.readouterr()
    assert not output.out and "403" in output.err


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("src/main.py", ["@python"]),
        ("other/src/main.py", ["@python"]),
        ("private/sub/test.py", []),
        ("docs/a.md", ["@docs"]),
        ("docs/sub/a.md", ["@default"]),
        ("src/lib/a.py", ["@lib"]),
        ("src/lib/inner/a.py", ["@lib"]),
        ("src/my file", ["a@example.org"]),
        ("other/docs/a.md", ["@default"]),
    ],
)
def test_last_matching_owners_rule_wins(kit, path, expected):
    rules = r"""* @default
*.py @python
/private/
docs/* @docs
/src/lib/**/a.py @lib
src/my\ file a@example.org
"""
    assert kit.owners(rules, path) == expected


def test_scrub_previews_each_file_then_replaces_only_on_request(kit, tmp_path, capsys):
    first = tmp_path / "draft"
    second = tmp_path / "notes"
    original = (
        b"# Continuation session 123\r\nSupersedes: old notes\r\nuid=1000 gid=1000\r\ngid: 45\r\n"
        b"Model: gpt-5\r\n[Sol-6]\r\nAstra: review\r\nReviewer: codex\r\nAgent: Qwen4\r\n"
        b"See (/tmp/work/result) and /tmp/notes.md.\r\n"
    )
    first.write_bytes(original)
    second.write_text("Codex uses the uid field and /var/tmp/info.", encoding="utf-8")
    args = ["scrub", str(first), str(second)]
    assert kit.main(args) == 0
    output = capsys.readouterr()
    assert output.out.splitlines() == ["See (<scratch>) and <scratch>.", second.read_text()]
    assert output.err.splitlines() == [
        f"{first}: 2 paths replaced, 9 lines removed",
        f"{second}: 0 paths replaced, 0 lines removed",
    ]
    assert first.read_bytes() == original
    with pytest.raises(SystemExit) as error:
        kit.main(args + ["--in"])
    assert error.value.code == 2
    assert first.read_bytes() == original
    assert kit.main(args + ["--in-place"]) == 0
    assert not capsys.readouterr().out
    assert first.read_bytes() == b"See (<scratch>) and <scratch>.\r\n"


def test_failed_replacement_keeps_original(kit, tmp_path, monkeypatch, capsys):
    path = tmp_path / "notes"
    path.write_text("/tmp/private", encoding="utf-8")

    def fail(source, target):
        raise OSError("cannot replace")

    monkeypatch.setattr(Path, "replace", fail)
    assert kit.main(["scrub", "--in-place", str(path)]) == 1
    assert "cannot replace" in capsys.readouterr().err
    assert path.read_text(encoding="utf-8") == "/tmp/private"
    assert list(tmp_path.iterdir()) == [path]


def test_email_prints_reviewed_body_unchanged_and_only_attachment_names(kit, tmp_path, capsys):
    path = tmp_path / "body"
    path.write_text("Reviewed text: /tmp/example", encoding="utf-8")
    args = [
        "email",
        "--to",
        "a@example.org",
        "--cc",
        "b@example.org",
        "--subject",
        "Review",
        "--body",
        str(path),
    ]
    assert kit.main(args + ["--attach", str(tmp_path / "case.txt"), "notes.md"]) == 0
    assert capsys.readouterr().out == (
        "To: a@example.org\nCc: b@example.org\nSubject: Review\n\n"
        "Reviewed text: /tmp/example\n\nAttachments: case.txt, notes.md\n"
    )
    assert kit.main(args) == 0
    assert capsys.readouterr().out.endswith("Attachments: none\n")
    with pytest.raises(SystemExit) as error:
        kit.main(args + ["--subject", "Review\nCc: other@example.org"])
    assert error.value.code == 2


def test_usage_and_read_errors_go_to_stderr(kit, tmp_path, capsys):
    with pytest.raises(SystemExit) as error:
        kit.main(["check", "bad"])
    assert error.value.code == 2
    assert "OWNER/REPO" in capsys.readouterr().err
    assert kit.main(["scrub", str(tmp_path / "missing")]) == 1
    output = capsys.readouterr()
    assert not output.out and "missing" in output.err
