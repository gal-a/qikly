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
NEW = ("\n\ndef discount(total, member):\n    if member and total > 100:\n"
       "        return total * 0.9\n    return total\n")


def git(folder, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    "-c", "core.autocrlf=false"] + list(args), cwd=str(folder),
                   check=True, capture_output=True)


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
    put(folder, "tests/conftest.py",
        "import os, sys\nsys.path.insert(0, os.path.join("
        "os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))\n")
    put(folder, "tests/test_pricing.py",
        "from shop.pricing import shipping\n\ndef test_ship():\n"
        "    assert shipping(10) == 5\n")
    put(folder, ".gitignore", "__pycache__/\nqikly-suite-score/\n")
    git(folder, "init", "-q")
    git(folder, "checkout", "-q", "-b", "main")
    git(folder, "add", "-A")
    git(folder, "commit", "-qm", "base")
    git(folder, "checkout", "-q", "-b", "feature")
    put(folder, "src/shop/pricing.py", OLD + NEW)
    put(folder, "tests/test_discount.py",
        "from shop.pricing import discount\n\ndef test_discount():\n"
        "    assert discount(200, True) == 180\n")
    git(folder, "add", "-A")
    git(folder, "commit", "-qm", "discount")
    return folder


def qikly(folder, *args):
    env = dict(os.environ, QIKLY_NO_VERSION_CHECK="1",
               PYTHONPATH=os.path.join(ROOT, "src"))
    return subprocess.run([sys.executable, "-m", "qikly.cli"] + list(args),
                          cwd=str(folder), capture_output=True, encoding="utf-8",
                          errors="replace", env=env, timeout=240)


SCORE = ("--score", "src/shop", "--with-tests", "tests")


def test_parse_diff_reads_only_new_lines_and_file_headers():
    diff = "\n".join([
        "diff --git a/a.py b/a.py", "--- a/a.py", "+++ b/a.py",
        "@@ -1 +1,2 @@", "-x = 1", "+x = 2", "+++ b/not_a_header.py",
        "@@ -9,3 +10,0 @@", "-gone",
        "@@ -20 +19 @@", "+y",
        "diff --git a/old.py b/old.py", "--- a/old.py", "+++ /dev/null",
        "@@ -1,2 +0,0 @@", "-z",
        "diff --git a/with space.py b/with space.py", "--- a/with space.py\t",
        "+++ b/with space.py\t", "@@ -0,0 +1 @@", "+q", ""])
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


def test_a_change_inside_a_wrapped_condition_is_found():
    source = ("def f(a, b):\n    if (a\n            and b):\n"
              "        raise ValueError\n    return 1\n")
    kinds = {d.split(",")[0] for _, _, d in ms.sites_on(source, {3})}
    assert kinds == {"and became or", "guard disabled"}
    # The body of the guard is not its condition.
    assert [d for _, _, d in ms.sites_on(source, {4})] == ["raise swallowed, line 4"]
    assert [s for s in ms.sites_on(source, None) if s[0] != "behaviour"] == ms.sites(source)


def test_only_the_new_lines_are_scored_and_the_output_is_pure_json(project):
    done = qikly(project, *SCORE, "--changed-since", "main", "--json")
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    assert out["status"] == "scored" and out["missed"] > 0
    assert out["planted"] == out["possible"]
    assert {m["file"] for m in out["misses"]} == {"src/shop/pricing.py"}
    assert min(m["line"] for m in out["misses"]) > 4
    assert out["questions"]
    assert out["comment"].startswith(so.MARKER)
    assert "--changed-since main" in out["comment"]
    assert "Only faults on lines changed since `main`" in (
        project / out["report"]).read_text(encoding="utf-8")


def test_max_missed_gates_and_is_off_without_it(project):
    run = SCORE + ("--changed-since", "main")
    assert qikly(project, *run).returncode == 0
    assert qikly(project, *run, "--max-missed", "0").returncode == 3
    assert qikly(project, *run, "--max-missed", "100").returncode == 0
    assert qikly(project, *run, "--max-missed", "-1").returncode == 2


def test_max_missed_does_not_pass_when_nothing_could_be_scored(project):
    put(project, "tests/test_pricing.py", "def test_broken():\n    assert False\n")
    done = qikly(project, *SCORE, "--changed-since", "main", "--max-missed", "100",
                 "--json")
    out = json.loads(done.stdout)
    assert done.returncode == 1
    assert out["status"] == "not_scored" and "do not pass" in out["reason"]


def test_nothing_changed_runs_no_tests(project):
    # A suite that would fail shows the tests were never run.
    put(project, "tests/test_pricing.py", "def test_broken():\n    assert False\n")
    done = qikly(project, *SCORE, "--changed-since", "HEAD", "--max-missed", "0",
                 "--json")
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["status"] == "nothing_changed"
    assert not (project / "qikly-suite-score").exists()


def test_a_changed_comment_holds_nothing_to_plant(project):
    put(project, "src/shop/pricing.py", OLD + NEW + "# a note\n")
    done = qikly(project, *SCORE, "--changed-since", "HEAD", "--json")
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["status"] == "nothing_changed"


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


@pytest.mark.parametrize("args", [
    ("--changed-since", "main"), ("--max-missed", "0"),
    ("--score-suite", "--changed-since", "main"),
])
def test_the_new_flags_need_score(project, args):
    done = qikly(project, *args)
    assert done.returncode == 2
    assert "goes with --score" in done.stderr


def _document(**over):
    base = {"status": "scored", "changed_since": "origin/main", "max_missed": None,
            "planted": 20, "missed": 12, "never_ran": [], "next": [], "command": None,
            "reason": None, "misses": [],
            "questions": [{"file": "a.py", "line": n, "code": "x = `y` @team",
                           "question": "Should `@x` pass for <b> @someone?"}
                          for n in range(12)]}
    base.update(over)
    return base


def test_the_comment_cannot_mention_anyone_and_stays_short():
    text = so.comment(_document())
    assert "`@x`" in text                       # inside code, left as written
    assert "@someone" not in text and "&lt;b>" in text
    assert "``x = `y` @team``" in text          # a longer fence holds backticks
    assert "and 2 more questions in the report" in text
    assert len(so.comment(_document(never_ran=["a" * 90000]))) <= so.COMMENT_LIMIT


@pytest.mark.parametrize("hostile", [
    "return a < '```@someone`'",
    "Should `a '``@someone`` b` pass?",
    "an unmatched ` then @someone <img> [x](http://example.invalid)",
    "\\` @someone ` and `ok`",
    "`one` ``two ` @someone`` ```",
])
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
    monkeypatch.setattr(version_check, "_get_json",
                        lambda url: asked.append(url) or {"info": {"version": "99.0.0"}})
    monkeypatch.setattr(cli, "INVOKED_FROM", str(project))
    monkeypatch.chdir(project)
    monkeypatch.setattr(sys, "argv", ["qikly", *SCORE, "--changed-since", "HEAD", "--json"])
    assert cli.main() == 0
    assert json.loads(capsys.readouterr().out)["status"] == "nothing_changed"
    assert not asked


def test_plain_score_says_nothing_to_change_and_names_a_syntax_error(project):
    put(project, "src/empty.py", "import os\n")
    run = ("--score", "src/empty.py", "--with-tests", "tests", "--json",
           "--max-missed", "0")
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
        _document(status="not_scored", reason="The tests do not pass."))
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
