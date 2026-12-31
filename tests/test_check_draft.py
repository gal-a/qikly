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


def test_quoted_test_definitions_do_not_count(draft, monkeypatch, capsys):
    path, run = draft
    path.write_text('"""\ndef test_example():\n    assert False\n"""\n')
    monkeypatch.setattr("shutil.which", lambda name: None)
    assert run() == 1
    assert "contains no test_ functions" in capsys.readouterr().err


def test_quoted_async_example_does_not_reject_a_real_test(draft, monkeypatch, capsys):
    path, run = draft
    path.write_text(
        'EXAMPLE = """\nasync def test_example():\n    pass\n"""\n\n'
        "def test_example_text():\n    assert 'async def' in EXAMPLE\n"
    )
    monkeypatch.setattr("shutil.which", lambda name: None)
    assert run() == 0
    assert "No tests ran" in capsys.readouterr().out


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


def test_case_hints_report_lines_without_draft_content(draft, monkeypatch, capsys):
    path, run = draft
    source = """\
import pytest
import shipping
from shipping import checkout
raise RuntimeError("private-source-literal")

def test_private_checkout():
    for value, expected in [("private-case", 0), ("another-case", 1)]:
        assert shipping.checkout(value) == expected

def test_private_checkout():
    for value in ("private-case", "another-case"):
        with pytest.raises(ValueError):
            checkout(value)

def test_transformed_inputs():
    expected = 2
    for value in [1, 2]:
        argument = str(value)
        result = checkout(text=argument)
        assert len(result) == expected
"""
    path.write_text(source)
    monkeypatch.setattr("shutil.which", lambda name: None)
    assert run() == 0
    out, err = capsys.readouterr()
    assert "No tests ran" in out
    assert "line 6  shadowed-test-definition" in out
    assert "line 7  looped-test-cases" not in out
    assert "Advisory test case hints." in out
    assert "line 11  looped-test-cases" in out
    assert "line 17  looped-test-cases" in out
    assert "private" not in out + err
    assert not err
    assert path.read_text() == source


@pytest.mark.parametrize(
    "body",
    [
        "    s = 0\n    for x in [1, 2]:\n        s = step(s, x)\n        assert s\n",
        "    saved = step(0, 1)\n    for key in ['a', 'b']:\n        assert key in saved\n",
        "    saved = step(0, 1)\n    for key in ['a', 'b']:\n        assert step(saved, key)\n",
        "    for x in [1, 2]:\n        value = step(0, x)\n        assert x > 0\n",
        "    for x in [1, 1]:\n        assert step(0, x)\n",
        "    for x in [1]:\n        assert step(0, x)\n",
        "    for x in [1, 2]:\n        assert fixture.advance(x)\n",
    ],
)
def test_case_hints_skip_shared_state_and_result_inspection(draft, monkeypatch, capsys, body):
    path, run = draft
    path.write_text("from shipping import step\n\ndef test_steps(fixture):\n" + body)
    monkeypatch.setattr("shutil.which", lambda name: None)
    assert run() == 0
    assert "looped-test-cases" not in capsys.readouterr().out


def test_case_hints_limit_counts_only_visible_loops(draft, monkeypatch, capsys):
    path, run = draft
    path.write_text(
        "import shipping\n"
        + "def test_order():\n    for x in [1, 2]: assert shipping.price(x)\n" * 12
    )
    monkeypatch.setattr("shutil.which", lambda name: None)
    assert run() == 0
    out = capsys.readouterr().out
    assert out.count("shadowed-test-definition") == 10
    assert "looped-test-cases" not in out
    assert "2 more." in out
