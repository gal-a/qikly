"""
Recording which code produced a run.

`qikly_version` is exact for an install from PyPI and misleading for a source
checkout: it only moves on release day, so 420 runs in this project's own
history are stamped 0.1.0 across weeks of changing code. The commit closes
that gap, and the guard below is the part that has to be right, because the
failure it prevents is a confident wrong answer rather than a missing one.
"""

import os
import sys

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


def _git_repo(path):
    """A real repository: these tests check what `_git` actually runs."""
    import subprocess

    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(path)], check=True, capture_output=True, timeout=60)
    return path


def test_git_returns_text_for_a_working_command(tmp_path):
    """
    Not mocked. Every caller compares the result to a path or a commit, so a
    stray newline or a `bytes` answer is a wrong answer. Both are invisible to
    the tests above because they replace `_git` itself.
    """
    repo = _git_repo(tmp_path / "repo")
    top = code_identity._git(["rev-parse", "--show-toplevel"], str(repo))
    assert isinstance(top, str)
    assert code_identity._same_path(top, str(repo))
    assert not top.endswith("\n")


def test_git_returns_none_when_the_command_fails(tmp_path):
    """A command that fails is absent, not an empty string or an error text."""
    repo = _git_repo(tmp_path / "repo")
    assert code_identity._git(["rev-parse", "--verify", "no-such-ref"], str(repo)) is None


def test_a_clean_tree_has_nothing_for_git_status_to_say(tmp_path):
    """
    The empty output of a clean `git status` must become None. `_collect` runs
    `bool()` on this, so a leftover newline would mark every clean run as
    having uncommitted changes.
    """
    repo = _git_repo(tmp_path / "repo")
    assert code_identity._git(["status", "--porcelain", "--", "src"], str(repo)) is None


def test_the_recorded_python_version_is_a_version():
    """`3.12.3` splits into one token; taking the second would raise."""
    version = code_identity.identity(refresh=True)["python_version"]
    assert isinstance(version, str)
    assert version == sys.version.split()[0]
    assert " " not in version


def test_identity_reads_the_machine_only_when_asked(monkeypatch):
    """
    Cached between calls, refreshed on request: a run asks three or four times
    and the answer cannot change inside one process, but `refresh=True` has to
    get through.
    """
    calls = []

    def fake_collect():
        calls.append(1)
        return {"qikly_version": "0.0.0"}

    monkeypatch.setattr(code_identity, "_collect", fake_collect)
    monkeypatch.setattr(code_identity, "_CACHE", None)
    code_identity.identity(refresh=True)
    assert len(calls) == 1
    code_identity.identity()
    assert len(calls) == 1
    code_identity.identity(refresh=True)
    assert len(calls) == 2
