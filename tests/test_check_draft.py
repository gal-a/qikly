"""Inspect a proposed module without importing it, paying for a retry or running tests."""

import json
import subprocess
import sys

import pytest

from qikly import cli

DRAFT = """\
from shipping import Driver
raise RuntimeError("draft was imported")

def test_fetch():
    assert Driver().last_run_id == "run1"
"""


@pytest.fixture
def draft(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    monkeypatch.setenv("QIKLY_NO_VERSION_CHECK", "1")
    path = tmp_path / "test shipping.py.txt"
    path.write_text(DRAFT)
    (tmp_path / "shipping.py").write_text("class Driver: pass\n")

    def run(*extra):
        monkeypatch.setattr(sys, "argv", ["qikly", "--check-draft", path.name, *extra])
        return cli.main()

    return path, run


def test_ty_hints_are_local_advisory_and_do_not_quote_values(draft, monkeypatch, capsys):
    path, run = draft
    monkeypatch.setattr("shutil.which", lambda name: "/bin/ty")

    def check(args, **kw):
        assert args[:2] == ["/bin/ty", "check"]
        assert str(path) in args and kw["cwd"] == str(path.parent)
        messages = [
            {
                "check_name": name,
                "description": "secret from the source",
                "location": {"path": path.name, "positions": {"begin": {"line": n}}},
            }
            for n, name in [(1, "unresolved-import"), (5, "missing-attribute")]
        ]
        return subprocess.CompletedProcess(args, 1, json.dumps(messages), "secret in log")

    monkeypatch.setattr(subprocess, "run", check)
    assert run() == 0
    out, err = capsys.readouterr()
    assert "missing-attribute" in out and "line 5" in out
    assert "secret" not in out + err
    assert out.index("missing-attribute") < out.index("unresolved-import")
    assert path.read_text() == DRAFT


@pytest.mark.parametrize("problem", ["absent", "timeout", "bad-output", "bad-config"])
def test_no_usable_checker_never_rejects_a_draft(draft, monkeypatch, capsys, problem):
    path, run = draft
    monkeypatch.setattr("shutil.which", lambda name: None if problem == "absent" else "/bin/ty")

    def broken(*a, **kw):
        if problem == "timeout":
            raise subprocess.TimeoutExpired("ty", 30)
        return subprocess.CompletedProcess([], 2 if problem == "bad-config" else 0, "oops", "")

    monkeypatch.setattr(subprocess, "run", broken)
    assert run() == 0
    assert "ty unavailable" in capsys.readouterr().out


def test_check_cannot_be_combined_with_a_paid_command(draft):
    _, run = draft
    assert run("--tasks", "SHIPPING") == 2


def test_checks_refuse_invalid_source_before_ty(draft, monkeypatch, capsys):
    path, run = draft
    path.write_text("def test_shipping(): assert 'private-literal'\n")
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail("called ty"))
    assert run() == 1
    message = capsys.readouterr().err
    assert "cannot fail" in message and "private-literal" not in message
    path.write_text("# coding: rot13\n")
    assert run() == 2
    assert "Cannot read" in capsys.readouterr().err
    path.unlink()
    assert run() == 2


def test_an_absolute_path_works_from_another_folder(draft, tmp_path, monkeypatch, capsys):
    """
    The command printed after `--propose-unit-tests` names the draft by its
    absolute path, because qikly runs from the project root while --check-draft
    reads a relative name from the folder the user is in.
    """
    path, _ = draft
    elsewhere = tmp_path / "docs" / "notes"
    elsewhere.mkdir(parents=True)
    monkeypatch.setattr(cli, "INVOKED_FROM", str(elsewhere))
    monkeypatch.setattr(sys, "argv", ["qikly", "--check-draft", str(path)])
    assert cli.main() == 0
    assert "No tests ran" in capsys.readouterr().out
