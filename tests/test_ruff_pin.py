"""
The Ruff that CI runs, the one the pre-commit configuration pins and the one the
contributor guide names are the same version, so a commit that passes locally does not fail
in CI, or the reverse, over a rule that one release added. And the hook runs the check CI runs.
"""

import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as handle:
        return handle.read()


def _lint_job():
    """The text of the `lint` job in ci.yml, up to the next job."""
    ci = _read(os.path.join(".github", "workflows", "ci.yml"))
    start = ci.index("\n  lint:")
    end = ci.index("\n  test:", start)
    return ci[start:end]


def test_ci_the_hook_and_the_guide_pin_the_same_ruff():
    # CI names the version once per command (the check and the layout check),
    # so the one version found must be the one the hook and the guide name.
    ci = set(re.findall(r'uvx "?ruff==([0-9][0-9.]*)', _lint_job()))
    hook = re.search(
        r"astral-sh/ruff-pre-commit\s+rev:\s*v([0-9][0-9.]*)", _read(".pre-commit-config.yaml")
    )
    guide = set(re.findall(r"uvx ruff==([0-9][0-9.]*)", _read("CONTRIBUTING.md")))
    assert len(ci) == 1 and hook and guide, (
        "a Ruff pin is missing from ci.yml, .pre-commit-config.yaml or CONTRIBUTING.md"
    )
    assert ci <= guide and ci.pop() == hook.group(1)


def test_ci_pins_ruff_once_and_does_not_upgrade_it_afterwards():
    job = _lint_job()
    # One version across the job, and no `--upgrade` that could drift from
    # the one the guide and the hook name.
    assert len(set(re.findall(r"ruff==([0-9][0-9.]*)", job))) == 1
    assert not re.search(r"(-U|--upgrade)[^\n]*ruff", job)


def test_the_hook_runs_the_check_and_ci_runs_the_same_one():
    assert re.search(r"id:\s*ruff-check\b", _read(".pre-commit-config.yaml"))
    assert re.search(r"^\s*uvx ruff==[0-9.]+ check\s*$", _lint_job(), re.M)
    assert re.search(r"uvx ruff==[0-9.]+ check\b", _read("CONTRIBUTING.md"))


def test_the_hook_and_ci_both_check_the_layout():
    assert re.search(r"id:\s*ruff-format\b", _read(".pre-commit-config.yaml"))
    assert re.search(r"^\s*uvx ruff==[0-9.]+ format --check\s*$", _lint_job(), re.M)
    assert re.search(r"uvx ruff==[0-9.]+ format --check\b", _read("CONTRIBUTING.md"))


def test_the_blame_ignore_file_lists_only_full_commit_hashes():
    lines = _read(".git-blame-ignore-revs").splitlines()
    hashes = [line.split("#")[0].strip() for line in lines if line.strip()]
    hashes = [h for h in hashes if h]
    assert hashes, "the file lists no commit"
    assert all(re.fullmatch(r"[0-9a-f]{40}", h) for h in hashes), hashes
