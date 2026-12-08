"""
Recording which code produced a run.

`qikly_version` is exact for an install from PyPI and misleading for a source
checkout: it only moves on release day, so 420 runs in this project's own
history are stamped 0.1.0 across weeks of changing code. The commit closes
that gap, and the guard below is the part that has to be right, because the
failure it prevents is a confident wrong answer rather than a missing one.
"""

import os
import subprocess

from qikly import code_identity


def test_an_installed_package_records_the_version_and_python(monkeypatch):
    """No git anywhere: still enough to identify a release."""
    monkeypatch.setattr(code_identity, "_git", lambda args, cwd: None)
    info = code_identity.identity(refresh=True)
    assert info["qikly_version"]
    assert info["python_version"]
    assert "git_commit" not in info and "git_dirty" not in info


def test_a_venv_inside_someone_elses_repo_is_not_mistaken_for_qikly(tmp_path, monkeypatch):
    """
    The trap. A virtual environment often sits inside the user's own
    repository, so git answers about *their* project. Recording their commit
    as qikly's would be worse than recording nothing.
    """
    their_repo = tmp_path / "their-project"
    package = their_repo / ".venv" / "Lib" / "site-packages" / "qikly"
    package.mkdir(parents=True)
    monkeypatch.setattr(
        code_identity, "_git", lambda args, cwd: str(their_repo) if args[0] == "rev-parse" else None
    )
    assert code_identity.checkout_root(str(package)) is None


def test_the_qikly_checkout_is_recognised(tmp_path, monkeypatch):
    """The same call, with the package where qikly's own layout puts it."""
    root = tmp_path / "qikly"
    package = root / "src" / "qikly"
    package.mkdir(parents=True)
    monkeypatch.setattr(
        code_identity, "_git", lambda args, cwd: str(root) if args[0] == "rev-parse" else None
    )
    assert code_identity.checkout_root(str(package)) == str(root)


def test_this_checkout_reports_its_commit():
    """
    Not mocked. Running from the repository, the real answer must include a
    commit, or the feature does nothing where it matters most.
    """
    import qikly

    package_dir = os.path.dirname(os.path.abspath(qikly.__file__))
    if code_identity.checkout_root(package_dir) is None:
        import pytest

        pytest.skip("not running from a qikly checkout")
    info = code_identity.identity(refresh=True)
    assert len(info["git_commit"]) == 12
    assert isinstance(info["git_dirty"], bool)


def test_describe_reads_as_one_line():
    plain = {"qikly_version": "0.4.3"}
    assert code_identity.describe(plain) == "qikly 0.4.3"
    tagged = dict(plain, git_tag="v0.4.3", git_commit="abcdef123456")
    assert code_identity.describe(tagged) == "qikly 0.4.3 (tag v0.4.3)"
    untagged = dict(plain, git_commit="abcdef123456", git_dirty=True)
    assert code_identity.describe(untagged) == (
        "qikly 0.4.3 (commit abcdef123456), uncommitted changes"
    )


def test_the_cache_is_a_copy_a_caller_cannot_corrupt():
    first = code_identity.identity(refresh=True)
    first["qikly_version"] = "tampered"
    assert code_identity.identity()["qikly_version"] != "tampered"


def test_a_run_summary_carries_the_identity(monkeypatch):
    """The point of all of it: the numbers and the code arrive together."""
    from qikly.orchestrator import run_summary

    prov = run_summary._provenance()
    assert prov["qikly_version"]
    assert prov["python_version"]


def test_a_real_git_command_comes_back_as_text(tmp_path):
    """
    The mocks in this file never exercise a real process, so `capture_output`
    and `text` could be flipped without a failure: stdout would be None or
    bytes and the caller would get an AttributeError or a bytes commit id.
    """
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    top = code_identity._git(["rev-parse", "--show-toplevel"], str(tmp_path))
    assert isinstance(top, str)
    assert os.path.normcase(os.path.realpath(top)) == os.path.normcase(
        os.path.realpath(str(tmp_path))
    )


def test_a_failing_git_command_is_nothing(tmp_path):
    """A non-zero exit is how git says no; it must not be read as an answer."""
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    assert code_identity._git(["rev-parse", "--verify", "no-such-ref"], str(tmp_path)) is None


def test_git_strips_the_padding_around_its_output(monkeypatch):
    class Done:
        returncode = 0
        stdout = "  abc123  \n"

    monkeypatch.setattr(code_identity.subprocess, "run", lambda *a, **k: Done())
    assert code_identity._git(["rev-parse", "HEAD"], ".") == "abc123"


def test_blank_git_output_is_nothing(monkeypatch):
    """An empty answer and no answer are the same thing: absent, not ""."""

    class Done:
        returncode = 0
        stdout = ""

    monkeypatch.setattr(code_identity.subprocess, "run", lambda *a, **k: Done())
    assert code_identity._git(["rev-parse", "HEAD"], ".") is None


def test_identity_answers_from_the_cache_without_collecting(monkeypatch):
    monkeypatch.setattr(code_identity, "_CACHE", {"cached": True})
    monkeypatch.setattr(
        code_identity,
        "_collect",
        lambda: (_ for _ in ()).throw(AssertionError("collected again")),
    )
    assert code_identity.identity() == {"cached": True}


def test_identity_refresh_collects_even_with_a_warm_cache(monkeypatch):
    monkeypatch.setattr(code_identity, "_CACHE", {"stale": True})
    monkeypatch.setattr(code_identity, "_collect", lambda: {"fresh": True})
    assert code_identity.identity(refresh=True) == {"fresh": True}


def test_python_version_is_the_first_word_of_sys_version(monkeypatch):
    monkeypatch.setattr(code_identity.sys, "version", "3.13.4 (main, Jul  1 2026)")
    assert code_identity.identity(refresh=True)["python_version"] == "3.13.4"
