"""
Tests for `check_remote_ready` tag resolution in `tools/release_check.py`.

Annotated tags (`git tag -a`) are tag objects whose own SHA differs from the
commit they point to. `git rev-parse <tag>` returns the tag object's SHA, so
comparing it to `HEAD` failed `release_check --after` on annotated tags.
"""

import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _release_check():
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    try:
        import release_check
    finally:
        sys.path.pop(0)
    return release_check


def _git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def _init_repo_with_remote(tmp_path):
    remote = tmp_path / "remote.git"
    local = tmp_path / "local"
    remote.mkdir()
    local.mkdir()

    _git(remote, "init", "--bare")
    _git(local, "init")
    _git(local, "config", "user.email", "test@example.com")
    _git(local, "config", "user.name", "Test User")

    (local / "README.md").write_text("hello\n", encoding="utf-8")
    _git(local, "add", "README.md")
    _git(local, "commit", "-m", "initial commit")
    _git(local, "branch", "-M", "main")
    _git(local, "remote", "add", "origin", str(remote))
    _git(local, "push", "-u", "origin", "main")
    return local


@pytest.mark.parametrize(
    "tag_args",
    [
        ("v0.6.9",),
        ("-a", "v0.6.9", "-m", "Release v0.6.9"),
    ],
    ids=["lightweight", "annotated"],
)
def test_check_remote_ready_accepts_lightweight_and_annotated_tags(tmp_path, monkeypatch, tag_args):
    rc = _release_check()
    local = _init_repo_with_remote(tmp_path)
    _git(local, "tag", *tag_args)

    results = []
    monkeypatch.setattr(rc, "ROOT", str(local))
    monkeypatch.setattr(rc, "public_remote", lambda: "origin")
    monkeypatch.setattr(rc, "_results", results)

    rc.check_remote_ready("0.6.9")

    tag_checks = [entry for entry in results if entry[0] == "the tag v0.6.9 points at HEAD"]
    assert len(tag_checks) == 1
    assert tag_checks[0][1] is True, tag_checks[0][2]


def test_check_remote_ready_rejects_annotated_tag_on_older_commit(tmp_path, monkeypatch):
    rc = _release_check()
    local = _init_repo_with_remote(tmp_path)
    _git(local, "tag", "-a", "v0.6.9", "-m", "Release v0.6.9")

    (local / "README.md").write_text("next\n", encoding="utf-8")
    _git(local, "add", "README.md")
    _git(local, "commit", "-m", "second commit")
    _git(local, "push", "origin", "main")

    results = []
    monkeypatch.setattr(rc, "ROOT", str(local))
    monkeypatch.setattr(rc, "public_remote", lambda: "origin")
    monkeypatch.setattr(rc, "_results", results)

    rc.check_remote_ready("0.6.9")

    tag_checks = [entry for entry in results if entry[0] == "the tag v0.6.9 points at HEAD"]
    assert len(tag_checks) == 1
    assert tag_checks[0][1] is False
