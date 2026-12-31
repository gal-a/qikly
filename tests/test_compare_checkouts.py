import hashlib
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
SIGNATURE = ("expected_exception=AssertionError", "expected_line=6")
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

    def run(*extra, trigger=TRIGGER, options=True, base="base", patch="patch", cwd=tmp_path):
        args = ["--compare-checkouts"]
        if options:
            args.extend(
                [
                    f"base={base}",
                    f"patch={patch}",
                    "module=shop",
                    "import_root=src",
                    f"control={CONTROL}",
                    f"trigger={trigger}",
                ]
            )
        return subprocess.run(
            [sys.executable, "-m", "qikly", *args, *extra],
            cwd=cwd,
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
    assert report["observed_patch_failure"] is None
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
        origin = Path(run["module_origin"])
        assert origin.parts[-3:] == (run["side"], "src", "shop.py")
        assert not origin.exists()
        assert [(event["nodeid"], event["phase"]) for event in run["phases"]] == [
            (node, phase) for node in (CONTROL, TRIGGER) for phase in ("setup", "call", "teardown")
        ]


@pytest.mark.parametrize(
    ("line", "status", "verdict"),
    [(6, 0, "signature_matched"), (5, 1, "inconclusive")],
)
def test_expected_failure_signature(run_pair, line, status, verdict):
    done = run_pair("expected_exception=AssertionError", f"expected_line={line}")
    assert done.returncode == status
    assert json.loads(done.stdout)["verdict"] == verdict


def _commit(checkout):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=checkout, text=True).strip()

    git("init", "-q")
    git("add", ".")
    git(
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.org",
        "commit",
        "--no-gpg-sign",
        "-qm",
        "test",
    )
    return git("rev-parse", "HEAD")


def _revisions(tmp_path):
    repo = tmp_path / "base"
    (repo / ".gitattributes").write_text("src/shop.py export-ignore\n")
    base = _commit(repo)
    (repo / "src/shop.py").write_bytes((tmp_path / "patch/src/shop.py").read_bytes())
    patch = _commit(repo)
    return repo, f"rev:{base}", f"rev:{patch}"


@pytest.mark.parametrize("external", [False, True])
def test_revisions_ignore_worktree_and_index(tmp_path, run_pair, external):
    test = tmp_path / "base" / TEST_FILE
    if external:
        test = test.rename(tmp_path / "reviewed.py")
    repo, base, patch = _revisions(tmp_path)
    (repo / "src/shop.py").write_text("raise AssertionError")
    subprocess.run(["git", "add", "src/shop.py"], cwd=repo, check=True)
    (repo / "src/shop.py").write_text("raise RuntimeError")
    (repo / "conftest.py").write_text("raise AssertionError")
    index = (repo / ".git/index").read_bytes()
    if external:
        (tmp_path / "compare.yaml").write_text(
            f"""base: {base}
patch: {patch}
module: shop
import_root: src
control: {CONTROL}
trigger: {TRIGGER}
expected_exception: AssertionError
expected_line: 6
test_source: reviewed.py
""",
            encoding="utf-8",
        )
        done = run_pair("../compare.yaml", cwd=repo, options=False)
    else:
        test.write_text("raise AssertionError")
        done = run_pair(*SIGNATURE, base=base, patch=patch, cwd=repo)
    assert done.returncode == 0, done.stderr + done.stdout
    report = json.loads(done.stdout)
    assert report["verdict"] == "signature_matched"
    assert report["expected_failure"] == report["observed_failure"]
    assert report["commits"] == {"base": base[4:], "patch": patch[4:]}
    # Git may normalize line endings when the test is committed.
    expected = (
        test.read_bytes()
        if external
        else subprocess.check_output(["git", "show", f"{base[4:]}:{TEST_FILE}"], cwd=repo)
    )
    digest = hashlib.sha256(expected).hexdigest()
    assert report["test_sha256"] == {"base": digest, "patch": digest}
    assert (repo / ".git/index").read_bytes() == index
    assert (repo / "src/shop.py").read_text() == "raise RuntimeError"
    if external:
        assert not (repo / TEST_FILE).exists()


def test_revisions_require_full_commits_and_signature(run_pair):
    a, b = "rev:" + "a" * 40, "rev:" + "b" * 40
    assert run_pair(base=a, patch=b).returncode == 2
    assert run_pair("test_source=reviewed.py", *SIGNATURE).returncode == 2
    for value in ("patch", "rev:HEAD", a, b[:12]):
        assert run_pair(*SIGNATURE, base=a, patch=value).returncode == 2


def test_revisions_reject_missing_commit_tree_and_wrong_signature(tmp_path, run_pair):
    repo, base, patch = _revisions(tmp_path)
    tree = subprocess.check_output(["git", "rev-parse", "HEAD^{tree}"], cwd=repo, text=True).strip()
    for invalid in (tree, "a" * 40):
        done = run_pair(*SIGNATURE, base=base, patch="rev:" + invalid, cwd=repo)
        assert done.returncode == 1
        report = json.loads(done.stdout)
        assert report["reason"] == "invalid_commit" and report["side"] == "patch"
        assert report["runs"] == []
    done = run_pair(SIGNATURE[0], "expected_line=5", base=base, patch=patch, cwd=repo)
    assert done.returncode == 1
    assert json.loads(done.stdout)["reason"] == "unexpected_failure_signature"


def test_revisions_refuse_tracked_symlinks_before_pytest(tmp_path, run_pair):
    repo, base, _ = _revisions(tmp_path)
    try:
        (repo / "link").symlink_to("src/shop.py")
    except OSError:
        pytest.skip("cannot create symlinks")
    patch = _commit(repo)
    done = run_pair(*SIGNATURE, base=base, patch="rev:" + patch, cwd=repo)
    assert done.returncode == 1
    report = json.loads(done.stdout)
    assert report["reason"] == "unsupported_git_entry" and report["runs"] == []


def test_both_pass(tmp_path, run_pair):
    (tmp_path / "base/src/shop.py").write_bytes((tmp_path / "patch/src/shop.py").read_bytes())
    done = run_pair()
    assert done.returncode == 3
    report = json.loads(done.stdout)
    assert report["verdict"] == "both_pass"
    assert report["observed_failure"] is None
    assert report["observed_patch_failure"] is None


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
        extra = ["timeout=1"]
    done = run_pair(*extra, trigger=trigger)
    assert done.returncode == 1, done.stderr
    report = json.loads(done.stdout)
    assert report["verdict"] == "inconclusive" and report["reason"] == reason
    assert report["observed_failure"] is None
    assert report["observed_patch_failure"] is None


def test_cli_requires_explicit_and_compatible_options(tmp_path, run_pair):
    empty = run_pair(options=False)
    assert empty.returncode == 2 and "plugins" in empty.stderr
    assert run_pair("base=base", options=False).returncode == 2
    assert run_pair("--compare-base", "base").returncode == 2
    assert run_pair("repeats=1").returncode == 2
    assert run_pair("python=./missing").returncode == 2
    assert run_pair("expected_line=6").returncode == 2
    assert run_pair("--help", options=False).returncode == 0
    assert not (tmp_path / "outputs").exists()


@pytest.mark.parametrize(
    "flag,values",
    [("--tasks", ["CALC_TAX"]), ("--bad-inputs", []), ("--repeats", ["0"]), ("--version", [])],
)
def test_compare_runs_alone(run_pair, flag, values):
    done = run_pair(flag, *values)
    assert done.returncode == 2 and not done.stdout
    assert f"cannot be combined with {flag}" in done.stderr


@pytest.mark.parametrize(
    "args",
    [
        ["--version", "--compare-checkouts=compare.yaml"],
        ["--compare-ch=compare.yaml", "--version"],
    ],
)
def test_version_refuses_attached_config_in_either_order(monkeypatch, args):
    from qikly import cli

    monkeypatch.setattr(sys, "argv", ["qikly", *args])
    with pytest.raises(SystemExit) as exc:
        cli._parse_args()
    assert exc.value.code == 2


def test_child_isolated_from_qikly_secrets_and_originals(tmp_path, run_pair, monkeypatch):
    monkeypatch.setenv("EXAMPLE_API_KEY", "private")
    for side in ("base", "patch"):
        checkout = tmp_path / side
        (checkout / ".env").write_text("PRIVATE=value")
        (checkout / "conftest.py").write_text(
            """import importlib.util
import os
from pathlib import Path

assert 'EXAMPLE_API_KEY' not in os.environ
assert 'PYTHONPATH' not in os.environ
assert not Path('.env').exists()
spec = importlib.util.find_spec('jira')
assert spec is None or Path(spec.origin).parent.name != 'qikly'
Path('side-effect').touch()
"""
        )
    done = run_pair()
    assert done.returncode == 0, done.stdout
    assert not list(tmp_path.glob("*/side-effect"))


@pytest.mark.parametrize("both", [True, False])
def test_patch_failure_reason(tmp_path, run_pair, both):
    good = tmp_path / "patch/src/shop.py"
    bad = tmp_path / "base/src/shop.py"
    original = good.read_bytes()
    good.write_bytes(bad.read_bytes())
    if not both:
        bad.write_bytes(original)
    done = run_pair()
    assert done.returncode == 1
    report = json.loads(done.stdout)
    assert report["reason"] == ("both_fail" if both else "patch_only_failure")
    failure = {"exception": "AssertionError", "test_line": 6}
    assert report["observed_failure"] == (failure if both else None)
    assert report["observed_patch_failure"] == failure


def test_both_fail_at_different_operations(tmp_path, run_pair):
    source = TEST_SOURCE.replace(
        "    assert shop.checkout(rate) == expected",
        "    actual = shop.checkout(rate)\n    assert actual == expected",
    )
    for side in ("base", "patch"):
        (tmp_path / side / TEST_FILE).write_text(source, encoding="utf-8")
    (tmp_path / "patch/src/shop.py").write_text(
        "def checkout(rate): return 1 / (100 - rate)\n", encoding="utf-8"
    )
    done = run_pair()
    assert done.returncode == 1
    report = json.loads(done.stdout)
    assert report["verdict"] == "inconclusive" and report["reason"] == "both_fail"
    assert report["observed_failure"] == {"exception": "AssertionError", "test_line": 7}
    assert report["observed_patch_failure"] == {"exception": "ZeroDivisionError", "test_line": 6}
    assert "division by zero" not in done.stdout + done.stderr


def test_explicit_plugins_interpreter_and_repeats(tmp_path, run_pair):
    for side in ("base", "patch"):
        checkout = tmp_path / side
        for name in ("one", "two"):
            (checkout / f"{name}.py").write_text(
                f"import pytest\n@pytest.fixture\ndef {name}(): return True\n"
            )
        (checkout / TEST_FILE).write_text(
            TEST_SOURCE.replace("rate, expected):", "rate, expected, one, two):")
        )
    done = run_pair(f"python={sys.executable}", "plugins=one,two", "repeats=3")
    assert done.returncode == 0, done.stdout
    report = json.loads(done.stdout)
    assert report["plugins"] == ["one", "two"]
    assert report["python"] == sys.executable
    assert [r["attempt"] for r in report["runs"]] == [1, 2, 3, 1, 2, 3]


def test_refuse_symlink_in_copy(tmp_path, run_pair):
    try:
        (tmp_path / "base/link").symlink_to(tmp_path / "patch/src/shop.py")
    except OSError:
        pytest.skip("cannot create symlinks")
    done = run_pair()
    assert done.returncode == 2
    assert "symlink" in done.stderr


def test_config_paths_are_relative_to_file_and_node_ids_to_checkouts(tmp_path, run_pair):
    folder = tmp_path / "config"
    folder.mkdir()
    try:
        python = os.path.relpath(sys.executable, folder)
    except ValueError:
        pytest.skip("interpreter and config are on different drives")
    (folder / "compare.yaml").write_text(
        f"""base: ../base
patch: ../patch
python: {python}
module: shop
import_root: src
control: {CONTROL}
trigger: {TRIGGER}
expected_exception: AssertionError
expected_line: 6
timeout: 30
""",
        encoding="utf-8",
    )
    done = run_pair("config/compare.yaml", options=False)
    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout)
    assert report["verdict"] == "signature_matched"
    assert report["python"] == sys.executable
    assert report["timeout"] == 30


@pytest.mark.parametrize(
    "word",
    ["module=other", "typo=x", "timeout=soon", "plugins=one,", "plugins=no:two", "compare.yaml"],
)
def test_bad_words_are_usage_errors(run_pair, word):
    done = run_pair(word)
    assert done.returncode == 2
    assert "Traceback" not in done.stderr and "--bad-inputs target=" not in done.stderr


@pytest.mark.parametrize(
    "entry", ["module: [shop]", "timeout: true", "repeats: 2.5", "plugins: 4", "runs: []"]
)
def test_bad_config_names_the_key(tmp_path, run_pair, entry):
    (tmp_path / "compare.yaml").write_text(
        f"base: base\npatch: patch\ncontrol: {CONTROL}\ntrigger: {TRIGGER}\n{entry}\n",
        encoding="utf-8",
    )
    done = run_pair("compare.yaml", options=False)
    assert done.returncode == 2
    assert entry.split(":")[0] in done.stderr and "Traceback" not in done.stderr
