"""
The release gate must notice a `uv.lock` that still names the old version.

0.7.1 went red on every CI job for exactly this and the gate said nothing.
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _module():
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    try:
        import release_check
    finally:
        sys.path.pop(0)
    return release_check


def _lock(monkeypatch, text):
    rc = _module()
    monkeypatch.setattr(rc, "read", lambda path: text if path == "uv.lock" else "")
    return rc


LOCK = (
    'version = 1\n\n[[package]]\nname = "qikly"\nversion = "0.7.0"\nsource = { editable = "." }\n'
)


def test_a_stale_lock_fails_the_gate(monkeypatch, capsys):
    rc = _lock(monkeypatch, LOCK)
    assert rc.check_lock_version("0.7.1") is False
    capsys.readouterr()


def test_a_matching_lock_passes(monkeypatch, capsys):
    rc = _lock(monkeypatch, LOCK)
    assert rc.check_lock_version("0.7.0") is True
    capsys.readouterr()


def test_a_lock_without_qikly_fails_rather_than_crashes(monkeypatch, capsys):
    rc = _lock(monkeypatch, 'version = 1\n\n[[package]]\nname = "other"\nversion = "1.0"\n')
    assert rc.check_lock_version("0.7.1") is False
    capsys.readouterr()


def test_the_real_lock_matches_the_real_version(capsys):
    rc = _module()
    assert rc.check_lock_version(rc.declared_versions()["pyproject.toml"]) is True
    capsys.readouterr()
