"""Coverage explains built-in misses without changing the tests used to score them."""

import json
import os
import subprocess
import sys

import pytest

from qikly import mutation_score as scoring

CODE = """\
MULTIPLIER = 2

def double(x):
    return x * 2

def unused(x):
    return x + 5
"""

SUITE = """\
import pytest
from calc import double

@pytest.mark.parametrize("x", [pytest.param(0, id="private-value")])
def test_zero(x):
    assert double(x) == 0

def test_again():
    assert double(0) == 0
"""


def project(folder, source=CODE, suite=SUITE):
    code = folder / "calc.py"
    code.write_text(source)
    tests = folder / "tests"
    tests.mkdir()
    (tests / "test_calc.py").write_text(suite)
    return scoring.from_paths(str(code), str(tests))


def cli(folder, *args):
    return subprocess.run(
        [sys.executable, "-m", "qikly", *args],
        env=dict(os.environ, QIKLY_PROJECT_ROOT=str(folder), QIKLY_NO_VERSION_CHECK="1"),
        cwd=folder,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_observations_follow_the_original_lines_and_the_score_still_gates(tmp_path):
    pytest.importorskip("coverage")
    project(tmp_path)
    # pytest can choose the test directory as its root, omitting it from node IDs.
    (tmp_path / "tests" / "pytest.ini").write_text("[pytest]\n")
    args = [
        "--score",
        "calc.py",
        "--with-tests",
        "tests",
        "--score-exhaustive",
        "--score-workers",
        "2",
        "--max-missed",
        "0",
        "--json",
    ]
    plain = cli(tmp_path, *args)
    assert plain.returncode == 3, plain.stderr
    before = json.loads(plain.stdout)
    assert "coverage" not in before and all("coverage" not in m for m in before["misses"])
    run = cli(tmp_path, *args, "--score-coverage")
    assert run.returncode == 3, run.stderr
    doc = json.loads(run.stdout)
    assert "--score-coverage" in doc["command"]
    assert doc["coverage"]["status"] == "measured"
    sites = {m["line"]: m.pop("coverage") for m in doc["misses"]}
    assert doc["misses"] == before["misses"]
    assert sites[1]["status"] == "unattributed" and sites[1]["outside_test"]
    assert sites[4]["status"] == "observed" and not sites[4]["outside_test"]
    assert sites[4]["tests"] == ["tests/test_calc.py::test_again", "tests/test_calc.py::test_zero"]
    assert sites[7]["status"] == "not_observed"
    assert "private-value" not in run.stdout
    report = (tmp_path / doc["report"]).read_text(encoding="utf-8")
    assert "background task" in doc["coverage"]["note"]
    assert doc["coverage"]["note"] in report
    assert "test_zero" in report and "test_again" in report
    assert "subprocess" in report and "private-value" not in report
    assert (tmp_path / "calc.py").read_text() == CODE
    assert not list(tmp_path.glob(".coverage*"))


def test_coverage_alone_cannot_start_a_run(tmp_path):
    run = cli(tmp_path, "--score-coverage")
    assert run.returncode == 2 and "--score" in run.stderr


def test_subprocess_catch_is_never_pruned(tmp_path):
    target = project(
        tmp_path,
        "def double(x): return x * 2\n",
        """\
import subprocess, sys
from calc import double

def test_zero():
    assert double(0) == 0

def test_command():
    assert subprocess.check_output(
        [sys.executable, "-c", "from calc import double; print(double(4))"], text=True
    ).strip() == "8"
""",
    )
    result = scoring.score(target, coverage=True)
    assert len(result["caught"]) == 1 and not result["missed"]
    assert result["coverage"]["status"] == "no_misses"


@pytest.mark.parametrize("verdict", ["timeout", "fail", "error", "pass"])
def test_missing_or_failed_trace_is_not_a_coverage_gap(tmp_path, monkeypatch, verdict):
    pytest.importorskip("coverage")
    target = project(tmp_path, "def double(x): return x * 2\n")
    original = scoring._suite_verdict

    def simulate(*args, **kwargs):
        if kwargs.get("plugin") == "_qikly_coverage":
            return verdict  # Even a green run without a trace cannot give evidence.
        return original(*args, **kwargs)

    monkeypatch.setattr(scoring, "_suite_verdict", simulate)
    result = scoring.score(target, coverage=True)
    assert result["coverage"]["status"] == "unavailable"
    assert len(result["missed"]) == 1 and "coverage" not in result["missed"][0]
    assert "unavailable" in scoring.render(result, [])
    if verdict == "timeout":
        assert "timed out" in result["coverage"]["note"]


def test_missing_coverage_preserves_the_score(tmp_path, monkeypatch):
    from qikly import score_coverage

    target = project(tmp_path, "def double(x): return x * 2\n")
    monkeypatch.setattr(score_coverage.importlib.util, "find_spec", lambda name: None)
    result = scoring.score(target, coverage=True)
    assert result["coverage"]["status"] == "unavailable"
    assert "Install coverage.py" in result["coverage"]["note"]
    assert len(result["missed"]) == 1


def test_import_and_test_can_both_reach_the_same_span(tmp_path):
    pytest.importorskip("coverage")
    target = project(tmp_path, "def double(x): return x * 2\n", SUITE + "\ndouble(0)\n")
    result = scoring.score(target, coverage=True)
    site = result["missed"][0]["coverage"]
    assert site["outside_test"] and site["tests"] and site["span"] == [1, 1]
    assert "Also observed outside a test" in scoring.render(result, [])


def test_generated_suite_merges_test_contexts_from_both_stages(tmp_path, monkeypatch):
    pytest.importorskip("coverage")
    monkeypatch.chdir(tmp_path)
    module = tmp_path / scoring.CODE_ROOT / "DOUBLE"
    module.mkdir(parents=True)
    (module / "calc.py").write_text("def double(x):\n    return x * 2\n")
    for stage in ("system", "integration"):
        tests = tmp_path / scoring.TEST_ROOT / "DOUBLE" / stage
        tests.mkdir(parents=True)
        # Identical node IDs in separate pytest roots must stay distinct.
        (tests / "pytest.ini").write_text("[pytest]\n")
        (tests / "test_calc.py").write_text(
            "from outputs.agent_src.code.DOUBLE.calc import double\n"
            "def test_zero(): assert double(0) == 0\n"
        )
    run = cli(tmp_path, "--score-suite", "--tasks", "DOUBLE", "--score-coverage")
    assert run.returncode == 0, run.stderr
    assert "Coverage shows" in run.stdout
    report = next((tmp_path / scoring.OUT_DIR).glob("*.md")).read_text(encoding="utf-8")
    for stage in ("integration", "system"):
        assert f"outputs/tests/DOUBLE/{stage}/test_calc.py::test_zero" in report


def test_active_pytest_cov_keeps_the_score_and_explains_the_missing_trace(tmp_path, monkeypatch):
    pytest.importorskip("pytest_cov")
    target = project(tmp_path, "def double(x): return x * 2\n")
    monkeypatch.setenv("PYTEST_ADDOPTS", "--cov=calc --cov-report=")
    result = scoring.score(target, coverage=True)
    assert len(result["missed"]) == 1 and "coverage" not in result["missed"][0]
    assert result["coverage"]["status"] == "unavailable"
    assert "pytest-cov" in result["coverage"]["note"]


def test_xdist_does_not_mislabel_every_line_as_unobserved(tmp_path, monkeypatch):
    pytest.importorskip("coverage")
    pytest.importorskip("xdist")
    target = project(tmp_path, "def double(x):\n    return x * 2\n")
    monkeypatch.setenv("PYTEST_ADDOPTS", "-n 2")
    result = scoring.score(target, coverage=True)
    assert len(result["missed"]) == 1
    assert result["coverage"]["status"] == "unavailable"
    assert "xdist" in result["coverage"]["note"]


def test_an_edit_during_scoring_cannot_attribute_old_lines_to_new_code(tmp_path, monkeypatch):
    pytest.importorskip("coverage")
    from qikly import score_coverage

    target = project(tmp_path, "def double(x): return x * 2\n")
    trace = score_coverage._trace

    def after_edit(*args):
        (tmp_path / "calc.py").write_text("\ndef double(x): return x * 2\n")
        return trace(*args)

    monkeypatch.setattr(score_coverage, "_trace", after_edit)
    result = scoring.score(target, coverage=True)
    assert result["coverage"]["status"] == "unavailable"
    assert "source changed" in result["coverage"]["note"]
    assert len(result["missed"]) == 1 and "coverage" not in result["missed"][0]
