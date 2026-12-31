import json
import os
from pathlib import Path
import py_compile
import subprocess
import sys

import pytest


SRC = Path(__file__).resolve().parents[1] / "src"
TEST_FILE = "tests/test_checkout.py"
CONTROL = f"{TEST_FILE}::test_checkout[paid]"
TRIGGER = f"{TEST_FILE}::test_checkout[free]"
TEST_SOURCE = """import pytest
import shop

@pytest.mark.parametrize('rate, expected', [(99, 1), (100, 0)], ids=['paid', 'free'])
def test_checkout(rate, expected):
    assert shop.checkout(rate) == expected, 'private pytest output'
"""


@pytest.fixture
def run_pair(tmp_path):
    # Equal-sized sources let the test leave a valid-looking stale .pyc in the patch.
    base_source = "def checkout(rate): return max(1, 100 - rate)\n"
    patch_source = "def checkout(rate): return max(0, 100 - rate)\n"
    for side, source in (("base", base_source), ("patch", patch_source)):
        checkout = tmp_path / side
        (checkout / "src").mkdir(parents=True)
        (checkout / "tests").mkdir()
        (checkout / "src/shop.py").write_text(source, encoding="utf-8")
        (checkout / TEST_FILE).write_text(TEST_SOURCE, encoding="utf-8")

    def run(*extra, trigger=TRIGGER, options=True):
        args = ["--verify-regression"]
        if options:
            args.extend(
                [
                    "--base",
                    "base",
                    "--patch",
                    "patch",
                    "--module",
                    "shop",
                    "--import-root",
                    "src",
                    "--control",
                    CONTROL,
                    "--trigger",
                    trigger,
                ]
            )
        return subprocess.run(
            [sys.executable, "-m", "qikly", *args, *extra],
            cwd=tmp_path,
            env=dict(os.environ, PYTHONPATH=str(SRC), PYTEST_ADDOPTS="--collect-only"),
            capture_output=True,
            text=True,
            timeout=25,
        )

    return run


def test_candidate_has_repeatable_phase_evidence(tmp_path, run_pair):
    patch_module = tmp_path / "patch/src/shop.py"
    correct = patch_module.read_bytes()
    original_stat = patch_module.stat()
    patch_module.write_bytes((tmp_path / "base/src/shop.py").read_bytes())
    os.utime(patch_module, ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns))
    py_compile.compile(str(patch_module), doraise=True)
    patch_module.write_bytes(correct)
    os.utime(patch_module, ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns))

    done = run_pair()
    assert done.returncode == 0, done.stderr
    assert "private pytest output" not in done.stdout + done.stderr
    report = json.loads(done.stdout)
    assert report["verdict"] == "candidate"
    assert report["observed_failure"] == {"exception": "AssertionError", "test_line": 6}
    assert [(run["side"], run["attempt"], run["pytest_exit_code"]) for run in report["runs"]] == [
        ("base", 1, 1),
        ("base", 2, 1),
        ("patch", 1, 0),
        ("patch", 2, 0),
    ]
    for run in report["runs"]:
        assert run["collected"] == [CONTROL, TRIGGER]
        assert run["issue"] is None and run["test_unchanged"]
        assert run["test_sha256"] == report["test_sha256"][run["side"]]
        assert Path(run["module_origin"]) == tmp_path / run["side"] / "src/shop.py"
        assert [(event["nodeid"], event["phase"]) for event in run["phases"]] == [
            (node, phase) for node in (CONTROL, TRIGGER) for phase in ("setup", "call", "teardown")
        ]


@pytest.mark.parametrize(
    ("line", "status", "verdict"),
    [(6, 0, "signature_matched"), (5, 1, "inconclusive")],
)
def test_expected_failure_signature(run_pair, line, status, verdict):
    done = run_pair("--expected-exception", "AssertionError", "--expected-line", str(line))
    assert done.returncode == status
    assert json.loads(done.stdout)["verdict"] == verdict


def test_both_pass(tmp_path, run_pair):
    (tmp_path / "base/src/shop.py").write_bytes((tmp_path / "patch/src/shop.py").read_bytes())
    done = run_pair()
    assert done.returncode == 0
    assert json.loads(done.stdout)["verdict"] == "both_pass"


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("different_file", "different_test_files"),
        ("missing", "unexpected_collection"),
        ("skip", "missing_or_extra_pytest_phases"),
        ("xfail", "unexpected_pytest_outcome"),
        ("setup", "missing_or_extra_pytest_phases"),
        ("teardown", "unexpected_pytest_outcome"),
        ("wrong_import", "module_imported_outside_root"),
        ("failed_control", "unexpected_pytest_outcome"),
        ("inconsistent", "inconsistent_repeats"),
        ("changed_during_test", "test_file_changed"),
        ("timeout", "timeout"),
    ],
)
def test_unusable_comparisons(tmp_path, run_pair, change, reason):
    base, patch = tmp_path / "base", tmp_path / "patch"
    trigger = TRIGGER
    extra = []
    if change == "different_file":
        (patch / TEST_FILE).write_text(TEST_SOURCE + "\n", encoding="utf-8")
    elif change == "missing":
        trigger = f"{TEST_FILE}::test_checkout[unknown]"
    elif change in ("skip", "xfail"):
        source = TEST_SOURCE.replace(
            "(100, 0)", f"pytest.param(100, 0, marks=pytest.mark.{change})"
        )
        for checkout in (base, patch):
            (checkout / TEST_FILE).write_text(source, encoding="utf-8")
    elif change in ("setup", "teardown"):
        fixture = "    yield\n" if change == "teardown" else ""
        (base / "conftest.py").write_text(
            "import pytest\n@pytest.fixture(autouse=True)\ndef broken_fixture():\n"
            + fixture
            + "    raise ValueError('unrelated fixture failure')\n",
            encoding="utf-8",
        )
    elif change == "wrong_import":
        (base / "src/shop.py").rename(base / "shop.py")
    elif change == "failed_control":
        (base / "src/shop.py").write_text("def checkout(rate): return -1\n", encoding="utf-8")
    elif change == "inconsistent":
        (base / "src/shop.py").write_text(
            "from pathlib import Path\n"
            "def checkout(rate):\n"
            "    if rate == 99: return 1\n"
            "    marker = Path('first-run')\n"
            "    if marker.exists(): return 0\n"
            "    marker.touch()\n"
            "    return 1\n",
            encoding="utf-8",
        )
    elif change == "changed_during_test":
        (base / "conftest.py").write_text(
            "from pathlib import Path\n"
            "def pytest_sessionfinish(session):\n"
            f"    with Path({TEST_FILE!r}).open('a') as out: out.write('\\n')\n",
            encoding="utf-8",
        )
    elif change == "timeout":
        (base / "conftest.py").write_text("import time\ntime.sleep(20)\n", encoding="utf-8")
        extra = ["--timeout", "1"]
    done = run_pair(*extra, trigger=trigger)
    assert done.returncode == 1, done.stderr
    report = json.loads(done.stdout)
    assert report["verdict"] == "inconclusive" and report["reason"] == reason


def test_cli_requires_explicit_and_compatible_options(tmp_path, run_pair):
    assert run_pair(options=False).returncode == 2
    assert run_pair("--expected-line", "6").returncode == 2
    assert run_pair("--tasks", "CALC_TAX").returncode == 2
    assert run_pair("--version").returncode == 2
    assert run_pair("--help", options=False).returncode == 0
    assert not (tmp_path / "outputs").exists()
