"""
`--score --changed-since`, `--json` and `--max-missed`: scoring a pull request.
"""

import json
import os
import shutil
import subprocess
import sys

import pytest
import yaml

import qikly.changed_lines as cl
import qikly.mutation_score as ms
import qikly.score_output as so

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")

OLD = "def shipping(total):\n    if total >= 50:\n        return 0\n    return 5\n"
NEW = (
    "\n\ndef discount(total, member):\n    if member and total > 100:\n"
    "        return total * 0.9\n    return total\n"
)


def git(folder, *args):
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.invalid",
            "-c",
            "core.autocrlf=false",
        ]
        + list(args),
        cwd=str(folder),
        check=True,
        capture_output=True,
    )


def put(folder, name, text):
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


@pytest.fixture
def project(tmp_path):
    """A src/ layout on a branch that added one function with a weak test."""
    folder = tmp_path / "project"
    put(folder, "src/shop/__init__.py", "")
    put(folder, "src/shop/pricing.py", OLD)
    put(
        folder,
        "tests/conftest.py",
        "import os, sys\nsys.path.insert(0, os.path.join("
        "os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))\n",
    )
    put(
        folder,
        "tests/test_pricing.py",
        "from shop.pricing import shipping\n\ndef test_ship():\n    assert shipping(10) == 5\n",
    )
    put(folder, ".gitignore", "__pycache__/\nqikly-suite-score/\n")
    git(folder, "init", "-q")
    git(folder, "checkout", "-q", "-b", "main")
    git(folder, "add", "-A")
    git(folder, "commit", "-qm", "base")
    git(folder, "checkout", "-q", "-b", "feature")
    put(folder, "src/shop/pricing.py", OLD + NEW)
    put(
        folder,
        "tests/test_discount.py",
        "from shop.pricing import discount\n\ndef test_discount():\n"
        "    assert discount(200, True) == 180\n",
    )
    git(folder, "add", "-A")
    git(folder, "commit", "-qm", "discount")
    return folder


def qikly(folder, *args):
    env = dict(os.environ, QIKLY_NO_VERSION_CHECK="1", PYTHONPATH=os.path.join(ROOT, "src"))
    return subprocess.run(
        [sys.executable, "-m", "qikly.cli"] + list(args),
        cwd=str(folder),
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=240,
    )


SCORE = ("--score", "src/shop", "--with-tests", "tests")


@pytest.mark.parametrize("as_json", [False, True])
def test_only_extra_faults_touching_the_diff_run_even_without_builtin_sites(project, as_json):
    put(project, "src/shop/pricing.py", OLD + NEW.replace("return total\n", "return member\n"))
    faults = [
        ("return 5", "return 6"),
        ("return total * 0.9\n    return member", "return total * 0.9\n    return total"),
    ]
    put(
        project,
        "faults.jsonl",
        "\n".join(
            json.dumps(dict(file="src/shop/pricing.py", original=old, replacement=new, why="rate"))
            for old, new in faults
        ),
    )
    args = (
        *SCORE,
        "--extra-faults",
        "faults.jsonl",
        "--changed-since",
        "HEAD",
        "--max-missed",
        "0",
    )
    done = qikly(project, *args, *(["--json"] if as_json else []))
    assert done.returncode == 0, done.stderr
    if as_json:
        out = json.loads(done.stdout)
        assert out["status"] == "scored" and out["planted"] == 0
        assert out["extra"]["refused"] == [[1, "does not touch a changed line"]]
        assert len(out["extra"]["missed"]) == 1
        assert "all 0" not in out["comment"]
        assert out["baseline_tests"]["passed"] >= 1
        with open(os.path.join(str(project), out["report"]), encoding="utf-8") as handle:
            assert "Your tests before any fault was planted:" in handle.read()
    else:
        assert "Your extra faults: 0 of 1 caught, 1 missed." in done.stdout
        assert "does not touch a changed line" in done.stdout
        assert "Your tests before any fault was planted:" in done.stdout


def test_parse_diff_reads_only_new_lines_and_file_headers():
    diff = "\n".join(
        [
            "diff --git a/a.py b/a.py",
            "--- a/a.py",
            "+++ b/a.py",
            "@@ -1 +1,2 @@",
            "-x = 1",
            "+x = 2",
            "+++ b/not_a_header.py",
            "@@ -9,3 +10,0 @@",
            "-gone",
            "@@ -20 +19 @@",
            "+y",
            "diff --git a/old.py b/old.py",
            "--- a/old.py",
            "+++ /dev/null",
            "@@ -1,2 +0,0 @@",
            "-z",
            "diff --git a/with space.py b/with space.py",
            "--- a/with space.py\t",
            "+++ b/with space.py\t",
            "@@ -0,0 +1 @@",
            "+q",
            "",
        ]
    )
    assert cl.parse_diff(diff) == {"a.py": {1, 2, 19}, "with space.py": {1}}


def test_changed_since_counts_commits_uncommitted_work_and_new_files(project):
    put(project, "src/shop/pricing.py", OLD.replace("50", "60") + NEW)
    put(project, "src/shop/extra.py", "A = 1\n")
    changed = cl.changed_since("main", str(project / "src"))
    lines = changed[cl.key(str(project / "src/shop/pricing.py"))]
    assert 2 in lines and 8 in lines and 1 not in lines
    assert changed[cl.key(str(project / "src/shop/extra.py"))] is None


def test_commits_that_landed_on_the_base_afterwards_do_not_count(project):
    git(project, "checkout", "-q", "main")
    put(project, "src/shop/later.py", "B = 2\n")
    git(project, "add", "-A")
    git(project, "commit", "-qm", "later")
    git(project, "checkout", "-q", "feature")
    changed = cl.changed_since("main", str(project))
    assert not any(path.endswith("later.py") for path in changed)


@pytest.mark.parametrize("ref", ["nothing-by-this-name", "--output=x"])
def test_a_ref_git_does_not_know_is_refused_with_the_fix(project, ref):
    with pytest.raises(cl.ChangedLinesError, match="fetch-depth: 0"):
        cl.changed_since(ref, str(project))


def test_a_folder_that_is_not_a_repository_says_so(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    with pytest.raises(cl.ChangedLinesError, match="git repository"):
        cl.changed_since("main", str(tmp_path))


def _fail_one_git_command(monkeypatch, name, result):
    """Make `git <name>` answer `result` and let every other git command run."""
    real = cl._git

    def fake(folder, *args):
        return result if args and args[0] == name else real(folder, *args)

    monkeypatch.setattr(cl, "_git", fake)


@pytest.mark.parametrize("name", ["diff", "ls-files"])
def test_a_git_failure_with_no_message_still_names_the_code_and_the_command(
    project, monkeypatch, name
):
    _fail_one_git_command(monkeypatch, name, (128, "", ""))
    with pytest.raises(cl.ChangedLinesError) as caught:
        cl.changed_since("main", str(project))
    message = str(caught.value)
    assert f"git {name} failed (exit code 128, git printed nothing)" in message
    assert f"The command was: git {name} " in message
    assert not message.rstrip(". ").endswith(":")


def test_a_git_failure_that_wrote_only_to_stdout_quotes_it(project, monkeypatch):
    _fail_one_git_command(monkeypatch, "diff", (1, "warning: unusual\nsecond line\n", ""))
    with pytest.raises(cl.ChangedLinesError, match="exit code 1, warning: unusual"):
        cl.changed_since("main", str(project))


def test_a_git_failure_with_an_error_text_keeps_it_first(project, monkeypatch):
    _fail_one_git_command(monkeypatch, "diff", (128, "ignored", "fatal: bad object abc\n"))
    with pytest.raises(cl.ChangedLinesError, match="exit code 128, fatal: bad object abc"):
        cl.changed_since("main", str(project))


def test_a_list_of_names_after_a_failure_is_one_short_line_not_the_whole_list(project, monkeypatch):
    names = "\0".join(f"file_{n}.py" for n in range(500))
    _fail_one_git_command(monkeypatch, "ls-files", (128, names, "  \n "))
    with pytest.raises(cl.ChangedLinesError) as caught:
        cl.changed_since("main", str(project))
    message = str(caught.value)
    assert "exit code 128, file_0.py (" not in message  # NUL is a line break here
    assert "exit code 128, file_0.py)" in message
    assert "file_1.py" not in message and "\0" not in message


def test_a_long_first_line_of_stdout_is_cut(project, monkeypatch):
    _fail_one_git_command(monkeypatch, "diff", (1, "x" * 5000, ""))
    with pytest.raises(cl.ChangedLinesError) as caught:
        cl.changed_since("main", str(project))
    assert "x" * 200 + "..." in str(caught.value)
    assert "x" * 201 not in str(caught.value)


def test_a_repository_lookup_that_fails_silently_still_gives_the_exit_code(project, monkeypatch):
    _fail_one_git_command(monkeypatch, "rev-parse", (128, "", ""))
    with pytest.raises(cl.ChangedLinesError, match="exit code 128, git printed nothing"):
        cl.changed_since("main", str(project))


def test_a_change_inside_a_wrapped_condition_is_found():
    source = (
        "def f(a, b):\n    if (a\n            and b):\n        raise ValueError\n    return 1\n"
    )
    kinds = {d.split(",")[0] for _, _, d in ms.sites_on(source, {3})}
    assert kinds == {"and became or", "guard disabled"}
    # The body of the guard is not its condition.
    assert [d for _, _, d in ms.sites_on(source, {4})] == ["raise swallowed, line 4"]
    assert [s for s in ms.sites_on(source, None) if s[0] != "behaviour"] == ms.sites(source)


def test_extra_faults_preserve_the_builtin_miss_limit_on_a_diff(project):
    fault = dict(
        file="src/shop/pricing.py", original="total * 0.9", replacement="total", why="no discount"
    )
    put(project, "faults.jsonl", json.dumps(fault))
    done = qikly(
        project,
        *SCORE,
        "--changed-since",
        "main",
        "--extra-faults",
        "faults.jsonl",
        "--json",
        "--max-missed",
        "0",
    )
    assert done.returncode == 3, done.stderr
    out = json.loads(done.stdout)
    assert out["missed"] > 0 and out["planted"] == out["possible"]
    assert out["extra"]["caught"][0]["why"] == "no discount"
    assert "built-in faults" in out["comment"]


def test_score_flags_pytest_options_without_printing_them(project, monkeypatch):
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k 'test_ship and not private_marker'")
    done = qikly(project, *SCORE, "--changed-since", "main", "--json")
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    assert out["baseline_tests"]["passed"] == 1
    assert out["pytest_addopts_set"] is True
    report = (project / out["report"]).read_text(encoding="utf-8")
    for text in (done.stderr, report, out["comment"]):
        assert "PYTEST_ADDOPTS" in text
    assert "private_marker" not in done.stdout + done.stderr + report


def test_only_the_new_lines_are_scored_and_the_output_is_pure_json(project, monkeypatch):
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    done = qikly(project, *SCORE, "--changed-since", "main", "--json")
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    assert out["status"] == "scored" and out["missed"] > 0
    assert out["baseline_tests"] == {"passed": 2, "skipped": 0, "skip_reasons": []}
    assert out["pytest_addopts_set"] is False
    assert "PYTEST_ADDOPTS" not in out["comment"]
    assert out["planted"] == out["possible"]
    assert {m["file"] for m in out["misses"]} == {"src/shop/pricing.py"}
    assert min(m["line"] for m in out["misses"]) > 4
    assert out["questions"]
    assert out["comment"].startswith(so.MARKER)
    assert "--changed-since main" in out["comment"]
    assert "Only faults on lines changed since `main`" in (project / out["report"]).read_text(
        encoding="utf-8"
    )


@pytest.mark.parametrize("workers", ["1", "2"])
def test_json_counts_skips_in_the_untouched_scoring_copy_once(project, workers):
    # These two tests pass in the checkout. The scoring copy has no .git.
    put(
        project,
        "tests/test_checkout.py",
        """from pathlib import Path
import pytest

@pytest.mark.skipif(not Path('.git').exists(), reason='needs a Git checkout')
def test_branch():
    pass

def test_commit():
    if not Path('.git').exists():
        pytest.skip('needs a Git checkout')

@pytest.mark.xfail
def test_known_failure():
    assert False
""",
    )
    put(
        project,
        "tests/test_optional.py",
        "import pytest\npytest.skip('optional', allow_module_level=True)\n",
    )
    done = qikly(project, *SCORE, "--score-workers", workers, "--score-mutants", "2", "--json")
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    assert out["skipped"] == 0
    assert out["baseline_tests"] == {
        "passed": 2,
        "skipped": 3,
        "skip_reasons": [
            {"reason": "needs a Git checkout", "count": 2},
            {"reason": "optional", "count": 1},
        ],
    }


def test_max_missed_gates_and_is_off_without_it(project):
    run = SCORE + ("--changed-since", "main")
    assert qikly(project, *run).returncode == 0
    done = qikly(project, *run, "--max-missed", "0", "--json")
    assert done.returncode == 3
    assert json.loads(done.stdout)["failed_limits"] == ["built_in"]
    assert qikly(project, *run, "--max-missed", "100").returncode == 0
    assert qikly(project, *run, "--max-missed", "-1").returncode == 2


def test_max_missed_does_not_pass_when_nothing_could_be_scored(project, monkeypatch):
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k test_broken")
    put(project, "tests/test_pricing.py", "def test_broken():\n    assert False\n")
    done = qikly(project, *SCORE, "--changed-since", "main", "--max-missed", "100", "--json")
    out = json.loads(done.stdout)
    assert done.returncode == 1
    assert out["status"] == "not_scored" and "do not pass" in out["reason"]
    assert out["baseline_tests"] is None
    assert out["pytest_addopts_set"] is True
    assert "PYTEST_ADDOPTS" in out["comment"]


def test_nothing_changed_runs_no_tests(project):
    # A suite that would fail shows the tests were never run.
    put(project, "tests/test_pricing.py", "def test_broken():\n    assert False\n")
    done = qikly(project, *SCORE, "--changed-since", "HEAD", "--max-missed", "0", "--json")
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    assert out["status"] == "nothing_changed"
    assert out["baseline_tests"] is None
    assert out["pytest_addopts_set"] is None
    assert not (project / "qikly-suite-score").exists()


def test_a_changed_comment_holds_nothing_to_plant(project):
    put(project, "src/shop/pricing.py", OLD + NEW + "# a note\n")
    done = qikly(project, *SCORE, "--changed-since", "HEAD", "--json")
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["status"] == "nothing_changed"


def test_changed_lines_all_marked_to_skip_are_counted_in_the_message(project):
    run = (*SCORE, "--changed-since", "HEAD", "--json")
    put(project, "src/shop/pricing.py", OLD + NEW + "LIMIT = 1 + 2  # qikly: skip\n")
    done = qikly(project, *run)
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    assert out["status"] == "nothing_changed"
    count = len(ms.sites_on("LIMIT = 1 + 2\n", None))
    assert count > 0
    assert out["reason"] == (
        "There is nothing to score on the lines changed since HEAD. " + ms.skip_note(count)
    )
    assert out["skipped"] == count
    # Nothing skipped: the message, and the sentence naming what it changes.
    put(project, "src/shop/pricing.py", OLD + NEW + "# a note\n")
    plain = json.loads(qikly(project, *run).stdout)
    assert plain["reason"] == (
        "The lines changed since HEAD hold nothing qikly knows how to change, "
        "so there is nothing to score. " + ms.changes_note(ms.PR_FAMILIES)
    )
    assert plain["skipped"] == 0


def test_nothing_to_score_names_the_kinds_of_line_it_changes(project):
    """#117: a user asked what qikly does change, not only what it found none of."""
    put(project, "src/shop/pricing.py", OLD + NEW + "# a note\n")
    out = json.loads(qikly(project, *SCORE, "--changed-since", "HEAD", "--json").stdout)
    assert out["status"] == "nothing_changed"
    for words in ("comparisons", "numbers", "guards", "return values"):
        assert words in out["reason"], out["reason"]


def test_a_whole_module_with_nothing_to_change_names_the_kinds_too(tmp_path):
    folder = tmp_path / "plain"
    put(folder, "src/shop/__init__.py", "")
    put(folder, "src/shop/plain.py", "def echo(value):\n    return value\n")
    put(
        folder,
        "tests/conftest.py",
        "import os, sys\nsys.path.insert(0, os.path.join("
        "os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))\n",
    )
    put(
        folder,
        "tests/test_plain.py",
        "from shop.plain import echo\n\ndef test_echo():\n    assert echo(1) == 1\n",
    )
    done = qikly(folder, *SCORE, "--json")
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    assert out["status"] == "nothing_changed"
    assert out["reason"] == (
        "There is nothing in that code qikly knows how to change, "
        "so there is nothing to score. " + ms.changes_note(ms.FAMILIES)
    )
    # A whole module is not scored for behaviour faults, so it does not name them.
    assert "return values" not in out["reason"]


def test_a_module_with_everything_skipped_is_not_told_what_qikly_changes(tmp_path):
    folder = tmp_path / "skipped"
    put(folder, "mod.py", "def big(n):\n    return n > 10  # qikly: skip\n")
    put(folder, "tests/test_mod.py", "from mod import big\n\ndef test_big():\n    big(1)\n")
    put(folder, "pyproject.toml", "")
    done = qikly(folder, "--score", "mod.py", "--json")
    reason = json.loads(done.stdout)["reason"]
    assert reason.endswith("so there is nothing to score."), reason


def test_a_module_with_everything_skipped_reports_skipped_count(tmp_path):
    folder = tmp_path / "skipped"
    # `1 + 2` has two faults qikly could plant (1 -> 2 and 2 -> 3), so skipped is 2.
    put(folder, "mod.py", "def add():\n    return 1 + 2  # qikly: skip\n")
    put(
        folder,
        "tests/test_mod.py",
        "from mod import add\n\ndef test_add():\n    assert add() == 3\n",
    )
    put(folder, "pyproject.toml", "")
    done = qikly(folder, "--score", "mod.py", "--json")
    out = json.loads(done.stdout)

    assert out["status"] == "nothing_changed", done.stderr
    assert out["skipped"] == 2, out
    assert out["reason"].endswith("so there is nothing to score."), out


def test_a_new_module_no_test_imports_reads_as_missed(project):
    put(project, "src/shop/untested.py", "def big(n):\n    return n > 10\n")
    done = qikly(project, *SCORE, "--changed-since", "HEAD", "--json")
    out = json.loads(done.stdout)
    assert out["status"] == "scored", done.stderr
    assert out["missed"] == out["planted"] > 0
    assert out["never_ran"] == ["src/shop/untested.py"]


def test_a_file_that_does_not_parse_is_named(project):
    put(project, "src/shop/pricing.py", OLD + "def broken(:\n")
    done = qikly(project, *SCORE, "--changed-since", "main", "--json")
    assert done.returncode == 1
    assert "does not parse" in json.loads(done.stdout)["reason"]


@pytest.mark.parametrize(
    "args",
    [
        ("--changed-since", "main"),
        ("--max-missed", "0"),
        ("--score-suite", "--changed-since", "main"),
    ],
)
def test_the_new_flags_need_score(project, args):
    done = qikly(project, *args)
    assert done.returncode == 2
    assert "goes with --score" in done.stderr


def _document(**over):
    base = {
        "status": "scored",
        "changed_since": "origin/main",
        "max_missed": None,
        "planted": 20,
        "missed": 12,
        "never_ran": [],
        "next": [],
        "command": None,
        "reason": None,
        "misses": [],
        "questions": [
            {
                "file": "a.py",
                "line": n,
                "code": "x = `y` @team",
                "question": "Should `@x` pass for <b> @someone?",
            }
            for n in range(12)
        ],
    }
    base.update(over)
    return base


def test_the_comment_cannot_mention_anyone_and_stays_short():
    text = so.comment(_document())
    assert "`@x`" in text  # inside code, left as written
    assert "@someone" not in text and "&lt;b>" in text
    assert "``x = `y` @team``" in text  # a longer fence holds backticks
    assert "and 2 more questions in the report" in text
    assert len(so.comment(_document(never_ran=["a" * 90000]))) <= so.COMMENT_LIMIT


@pytest.mark.parametrize(
    "hostile",
    [
        "return a < '```@someone`'",
        "Should `a '``@someone`` b` pass?",
        "an unmatched ` then @someone <img> [x](http://example.invalid)",
        "\\` @someone ` and `ok`",
        "`one` ``two ` @someone`` ```",
    ],
)
def test_no_backtick_trick_lets_a_name_out_of_code(hostile):
    text = so._plain(hostile)
    # What is left after taking out the code spans, as markdown reads them,
    # holds nothing active.
    outside = so._SPAN.sub(" ", text.replace("\\\\", "").replace("\\`", ""))
    assert "`" not in outside
    assert "@someone" not in outside and "<img" not in outside
    assert "[x]" not in outside.replace("\\[", "")


def test_a_cut_comment_keeps_its_footer():
    text = so.comment(_document(never_ran=["a" * 90000]))
    assert len(text) <= so.COMMENT_LIMIT and text.endswith("</sub>")


def test_json_stays_pure_when_a_newer_release_exists(project, capsys, monkeypatch):
    from qikly import cli, version_check

    monkeypatch.delenv(version_check.NO_CHECK_ENV, raising=False)
    asked = []
    monkeypatch.setattr(
        version_check, "_get_json", lambda url: asked.append(url) or {"info": {"version": "99.0.0"}}
    )
    monkeypatch.setattr(cli, "INVOKED_FROM", str(project))
    monkeypatch.chdir(project)
    monkeypatch.setattr(sys, "argv", ["qikly", *SCORE, "--changed-since", "HEAD", "--json"])
    assert cli.main() == 0
    assert json.loads(capsys.readouterr().out)["status"] == "nothing_changed"
    assert not asked


def test_plain_score_says_nothing_to_change_and_names_a_syntax_error(project):
    put(project, "src/empty.py", "import os\n")
    run = ("--score", "src/empty.py", "--with-tests", "tests", "--json", "--max-missed", "0")
    done = qikly(project, *run)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["status"] == "nothing_changed"
    put(project, "src/empty.py", "def broken(:\n")
    done = qikly(project, *run)
    assert done.returncode == 1
    assert "does not parse" in json.loads(done.stdout)["reason"]


def test_the_comment_says_when_it_can_block():
    assert "fail nothing" in so.comment(_document())
    assert "fail nothing" not in so.comment(_document(max_missed=0))
    # With no score the check fails, so the comment must not say it cannot.
    assert "fail nothing" not in so.comment(
        _document(status="not_scored", reason="The tests do not pass.")
    )
    assert "noticed all 20" in so.comment(_document(missed=0))


def test_the_workflow_template_matches_what_qikly_prints():
    path = os.path.join(ROOT, "docs", "examples", "qikly-score-pr.yml")
    text = open(path, encoding="utf-8").read()
    workflow = yaml.safe_load(text)
    assert so.MARKER in text and "nothing_changed" in text
    steps = workflow["jobs"]["score"]["steps"]
    assert steps[0]["with"] == {"fetch-depth": 0, "persist-credentials": False}
    command = next(s for s in steps if s.get("name") == "Score the changed lines")
    assert "--changed-since" in command["run"] and "--json" in command["run"]
    # A branch name is never pasted into the script itself.
    assert "${{" not in command["run"]
    assert "pull_request_target" not in text
    # A score that could not be taken turns the check red.
    assert "||" not in command["run"]


def head(folder, ref="HEAD"):
    done = subprocess.run(
        ["git", "rev-parse", ref],
        cwd=str(folder),
        capture_output=True,
        encoding="utf-8",
        check=True,
    )
    return done.stdout.strip()


def test_provenance_names_the_commit_the_base_and_the_tests_the_branch_changed(project):
    info = cl.provenance("main", str(project / "src"), str(project / "tests"))
    assert info["commit"] == head(project)
    assert info["base"] == head(project, "main")
    assert info["tests_changed"] == ["tests/test_discount.py"]


def test_provenance_counts_uncommitted_and_new_test_files_and_ignores_the_rest(project):
    put(project, "tests/test_pricing.py", "# edited, not committed\n")
    put(project, "tests/test_new.py", "def test_x():\n    pass\n")
    put(project, "tests/data.txt", "not python\n")
    info = cl.provenance("main", str(project / "src"), str(project / "tests"))
    assert info["tests_changed"] == [
        "tests/test_discount.py",
        "tests/test_new.py",
        "tests/test_pricing.py",
    ]


def test_a_branch_that_leaves_the_tests_alone_changes_none(project):
    git(project, "checkout", "-q", "-b", "src-only", "main")
    put(project, "src/shop/pricing.py", OLD + NEW)
    git(project, "add", "-A")
    git(project, "commit", "-qm", "src only")
    assert (
        cl.provenance("main", str(project / "src"), str(project / "tests"))["tests_changed"] == []
    )


def test_tests_that_are_not_given_or_are_outside_the_repository_are_not_known(project, tmp_path):
    assert cl.provenance("main", str(project / "src"))["tests_changed"] is None
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    assert cl.provenance("main", str(project / "src"), str(outside))["tests_changed"] is None


def test_json_names_the_commit_and_the_tests_the_branch_changed(project):
    done = qikly(project, *SCORE, "--changed-since", "main", "--json")
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    assert out["commit"] == head(project) and out["base_commit"] == head(project, "main")
    assert out["tests_changed"] == ["tests/test_discount.py"]
    assert "Scored commit `%s`" % head(project)[:7] in out["comment"]
    assert "also changes tests that were scored: `tests/test_discount.py`" in out["comment"]
    assert out["comment"].rstrip().endswith("</sub>")


def test_without_changed_since_the_new_fields_are_empty_and_the_comment_unchanged(project):
    out = json.loads(qikly(project, *SCORE, "--json").stdout)
    assert out["commit"] is None and out["base_commit"] is None and out["tests_changed"] is None
    assert "Scored commit" not in out["comment"] and "also changes tests" not in out["comment"]


def _prov_document(**more):
    doc = {
        "status": "scored",
        "reason": None,
        "changed_since": "main",
        "max_missed": None,
        "planted": 4,
        "missed": 0,
        "misses": [],
        "questions": [],
        "never_ran": [],
        "next": [],
        "command": None,
        "commit": "a" * 40,
        "tests_changed": [],
    }
    doc.update(more)
    return doc


def test_the_comment_names_the_commit_and_says_nothing_about_tests_when_none_changed():
    text = so.comment(_prov_document())
    assert "Scored commit `aaaaaaa`." in text and "also changes tests" not in text


def test_the_comment_lists_at_most_five_changed_tests_and_cannot_mention_anyone():
    names = ["tests/test_%d.py" % n for n in range(7)] + ["tests/@alice`.py"]
    text = so.comment(_prov_document(tests_changed=names[:7]))
    assert "and 2 more" in text and "`tests/test_0.py`" in text and "test_5.py" not in text
    hostile = so.comment(_prov_document(tests_changed=["tests/@alice`.py"]))
    line = [l for l in hostile.splitlines() if "also changes tests" in l][0]
    assert so._code("tests/@alice`.py") in line
    assert "<" not in line


def test_there_is_no_tests_line_when_nothing_was_scored():
    for status in ("not_scored", "nothing_changed"):
        text = so.comment(
            _prov_document(status=status, reason="x", tests_changed=["tests/test_a.py"])
        )
        assert "also changes tests" not in text
        assert "Scored commit" not in text


def test_a_deleted_test_is_listed_apart_from_the_changed_ones(project):
    git(project, "rm", "-q", "tests/test_pricing.py")
    git(project, "commit", "-qm", "drop a test")
    info = cl.provenance("main", str(project / "src"), str(project / "tests"))
    assert info["tests_deleted"] == ["tests/test_pricing.py"]
    assert info["tests_changed"] == ["tests/test_discount.py"]


def test_the_comment_says_deleted_tests_were_not_scored_and_says_it_before_the_lists():
    doc = _prov_document(
        missed=1,
        planted=4,
        tests_changed=["tests/test_a.py"],
        tests_deleted=["tests/test_gone.py"],
        questions=[{"file": "src/a.py", "line": 3, "question": "What at 100?", "code": "x"}],
    )
    text = so.comment(doc)
    assert "also changes tests that were scored: `tests/test_a.py`" in text
    assert "also deletes tests: `tests/test_gone.py`. They were not scored." in text
    assert text.index("also deletes tests") < text.index("What at 100?")


def test_provenance_refuses_what_it_cannot_read(tmp_path, monkeypatch, project):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    with pytest.raises(cl.ChangedLinesError, match="no repository"):
        cl.provenance("main", str(tmp_path / "nowhere-in-git"))
    with pytest.raises(cl.ChangedLinesError, match="share"):
        cl.provenance("no-such-ref", str(project / "src"))


def test_a_tests_folder_with_pattern_characters_is_that_folder(project):
    put(project, "tests/[ab]/test_x.py", "def test_x():\n    pass\n")
    put(project, "tests/a/test_y.py", "def test_y():\n    pass\n")
    git(project, "add", "-A")
    git(project, "commit", "-qm", "two folders")
    info = cl.provenance("main", str(project / "src"), str(project / "tests" / "[ab]"))
    assert info["tests_changed"] == ["tests/[ab]/test_x.py"]


def test_a_long_comment_shows_the_checks_that_were_disabled_first():
    questions = [
        {
            "file": "a.py",
            "line": n,
            "code": None,
            "question": f"question {n}",
            "family": "validation" if n in (15, 16) else "arithmetic",
        }
        for n in range(1, 21)
    ]
    text = so.comment(_document(questions=questions, planted=20, missed=20))
    assert "question 15" in text and "question 16" in text
    assert text.count("- `a.py`, line") == so.SHOWN
    assert "question 11" not in text, "the rest stay in the report"
    # shown in file order, not in the order of priority
    assert text.index("question 1\n") < text.index("question 15")


def test_a_short_comment_keeps_every_question_in_order():
    questions = [
        {"file": "a.py", "line": n, "code": None, "question": f"q{n}", "family": "arithmetic"}
        for n in range(1, 4)
    ]
    text = so.comment(_document(questions=questions, planted=3, missed=3))
    assert text.index("q1") < text.index("q2") < text.index("q3")


def test_a_comment_with_many_disabled_checks_shows_the_first_ten_and_counts_the_rest():
    questions = [
        {"file": "a.py", "line": n, "code": None, "question": f"q{n}.", "family": "validation"}
        for n in range(1, 13)
    ] + [
        {"file": "a.py", "line": n, "code": None, "question": f"q{n}.", "family": "arithmetic"}
        for n in range(13, 16)
    ]
    text = so.comment(_document(questions=questions, planted=15, missed=15))
    assert text.index("q1.") < text.index("q10.") and "q11." not in text and "q13." not in text
    assert "and 5 more questions in the report" in text


def test_the_family_of_a_miss_reaches_the_json_questions(tmp_path):
    import qikly.score_questions as sq

    source = tmp_path / "m.py"
    source.write_text("def f(x):" + chr(10) + "    return x.strip()" + chr(10), encoding="utf-8")
    miss = {
        "file": "m.py",
        "path": str(source),
        "family": "validation",
        "change": ".strip() dropped, line 2",
    }
    questions = sq.build([miss])
    assert questions and questions[0]["family"] == "validation"
    result = {
        "task": "m.py",
        "baseline": True,
        "caught": [{"file": "m.py", "change": "x"}],
        "missed": [miss],
        "total": 2,
        "questions": questions,
    }
    document = so.build(
        {"result": result, "command": None, "report": None}, 0, None, None, str(tmp_path)
    )
    assert [q["family"] for q in document["questions"]] == ["validation"]


def test_the_comment_says_what_a_failing_test_may_mean_only_when_there_are_questions():
    from qikly.score_questions import BUG_CHECK

    assert so.comment(_document()).count(BUG_CHECK) == 1
    assert so.comment(_document(next=["Next: qikly --scaffold a.py"])).count(BUG_CHECK) == 1
    for quiet in (
        _document(questions=[]),
        _document(missed=0),
        _document(status="not_scored", reason="no tests"),
        _document(status="nothing_changed", reason="no code changed"),
    ):
        assert BUG_CHECK not in so.comment(quiet)


def test_the_comment_says_when_the_faults_are_a_sample():
    text = so.comment(_document(possible=90, attempted=20))
    assert "A sample: 20 of 90 possible faults were planted." in text
    assert "`--score-mutants 90` plants them all" in text
    assert "sample" not in so.comment(_document(possible=20, attempted=20)).lower()
    assert "sample" not in so.comment(_document(possible=None, attempted=None)).lower()


def test_the_comment_says_it_for_a_run_that_caught_everything_too():
    text = so.comment(_document(possible=90, attempted=20, missed=0, questions=[]))
    assert "the tests noticed all" in text and "A sample: 20 of 90" in text


def test_the_json_carries_the_counts_the_sample_line_uses():
    result = {
        "task": "a.py",
        "baseline": True,
        "caught": [{"file": "a.py", "change": "x"}],
        "missed": [],
        "total": 1,
        "sites": 50,
        "attempted": 12,
    }
    document = so.build({"result": result, "command": None, "report": None}, 0, None, None, ".")
    assert (document["possible"], document["attempted"]) == (50, 12)


def test_the_comment_and_json_say_when_faults_were_left_out():
    assert "2 faults were left out" in so.comment(_document(skipped=2))
    assert "left out" not in so.comment(_document(skipped=0))


def test_the_json_lists_the_counts_per_file():
    base = "/proj/pkg"
    caught = [{"file": "a.py", "path": f"{base}/a.py", "change": "x"}]
    missed = [{"file": "b.py", "path": f"{base}/b.py", "change": "y, line 3"}]
    result = {"task": "pkg", "baseline": True, "caught": caught, "missed": missed, "total": 2}
    document = so.build({"result": result, "command": None, "report": None}, 0, None, None, ".")
    assert {f["file"]: (f["planted"], f["missed"]) for f in document["files"]} == {
        "/proj/pkg/a.py": (1, 0),
        "/proj/pkg/b.py": (1, 1),
    }
    assert document["files"][0]["file"] == document["misses"][0]["file"], "same labels in both"


def test_the_json_has_no_files_when_nothing_was_scored():
    document = so.build({"result": {}, "command": None, "report": None}, 1, None, None, ".")
    assert document["files"] == []


def test_an_extra_fault_outside_the_diff_does_not_stop_the_built_in_score(project):
    fault = dict(file="src/shop/pricing.py", original="return 5", replacement="return 6", why="old")
    put(project, "faults.jsonl", json.dumps(fault))
    done = qikly(
        project, *SCORE, "--changed-since", "main", "--extra-faults", "faults.jsonl", "--json"
    )
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    assert out["status"] == "scored" and out["planted"] > 0
    assert out["extra"]["refused"] == [[1, "does not touch a changed line"]]
    assert not out["extra"]["missed"] and not out["extra"]["caught"]


@pytest.mark.parametrize(
    "since, original, expected",
    [("main", "return 5", 1), ("HEAD", "return 5", 3), ("main", "return total * 0.9", 0)],
)
def test_required_faults_must_touch_the_diff(project, since, original, expected):
    fault = dict(file="src/shop/pricing.py", original=original, replacement="return 6", why="rate")
    put(project, "faults.jsonl", json.dumps(fault))
    done = qikly(
        project,
        *SCORE,
        "--changed-since",
        since,
        "--extra-faults",
        "faults.jsonl",
        "--max-missed",
        "extra=0",
        "--json",
    )
    assert done.returncode == json.loads(done.stdout)["exit_code"] == expected


def test_a_diff_with_nothing_plantable_and_no_extra_fault_on_it_is_not_an_error(project):
    pricing = project / "src/shop/pricing.py"
    put(project, "src/shop/pricing.py", pricing.read_text() + "# a note\n")
    fault = dict(file="src/shop/pricing.py", original="return 5", replacement="return 6", why="old")
    put(project, "faults.jsonl", json.dumps(fault))
    done = qikly(project, *SCORE, "--changed-since", "HEAD", "--extra-faults", "faults.jsonl")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "nothing to score" in done.stdout
