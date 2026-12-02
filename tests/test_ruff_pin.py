"""
The Ruff that CI installs and the one the pre-commit configuration pins are the same
version, so a commit that passes locally does not fail in CI, or the reverse, over a
rule that one release added.
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as handle:
        return handle.read()


def test_ci_and_the_pre_commit_config_pin_the_same_ruff():
    ci = re.search(r'ruff==([0-9][0-9.]*)', _read(os.path.join(".github", "workflows", "ci.yml")))
    hook = re.search(r"astral-sh/ruff-pre-commit\s+rev:\s*v([0-9][0-9.]*)", _read(".pre-commit-config.yaml"))
    assert ci and hook, "a Ruff pin is missing from ci.yml or .pre-commit-config.yaml"
    assert ci.group(1) == hook.group(1)


def test_the_lint_job_checks_what_the_docs_say_it_checks():
    assert "ruff check src tests tools" in _read(os.path.join(".github", "workflows", "ci.yml"))
    assert "ruff check src tests tools" in _read("CONTRIBUTING.md")
