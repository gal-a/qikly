# -*- coding: utf-8 -*-
"""
`--bad-inputs ... against=REF`: run the same edited inputs on the code now and
on the code as it was where the branch left REF, and list what changed verdict.

What these pin: a verdict difference is reported as widened or narrowed and is
never called a bug; a base that cannot be loaded is told apart from a file that
is new; the base run really imports the base (a sibling pulled from the working
tree, or a copy installed elsewhere, is refused rather than compared); noise
(a timeout, a difference that does not repeat) is not reported as a change; and
the user's own repository, index and `.git` folder are left as they were.
Each case builds a small git repository in a temporary folder. No model, no
network.
"""
import hashlib
import json
import os
import shutil
import subprocess
import textwrap

import pytest

from qikly import bad_inputs as bi

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")

STRICT = textwrap.dedent('''\
    def parse(text):
        if not text.isdigit():
            raise ValueError("not digits")
        return int(text)
''')
LENIENT = textwrap.dedent('''\
    def parse(text):
        text = text.rstrip("!")
        if not text.isdigit():
            raise ValueError("not digits")
        return int(text)
''')
ENTRIES = [{"name": "bang", "op": "insert", "where": "end", "text": "!"},
           {"name": "question", "op": "insert", "where": "end", "text": "?"}]


def _git(repo, *args):
    done = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
         "-c", "core.autocrlf=false"] + list(args), cwd=str(repo), capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout


def _write(repo, name, text):
    path = os.path.join(str(repo), name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    return path


def _repo(tmp_path, files):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    for name, text in files.items():
        _write(repo, name, text)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    return repo


def _compare(repo, tmp_path, target=None, seeds=("12",), entries=ENTRIES, against="HEAD", **more):
    target = target or (os.path.join(str(repo), "rulebook.py") + ":parse")
    more.setdefault("sys_path", [str(repo)])
    return bi.run_bad_inputs(target, list(seeds), entries, timeout=more.pop("timeout", 5),
                             out_dir=str(tmp_path / "out"), against=against, where=str(repo), **more)


def _texts(result):
    return [v["text"] for v in result["variants"]]


def _differing_texts(result):
    return [_texts(result)[k] for k in result["against"]["differing"]]


def test_a_branch_that_accepts_more_is_reported_as_widened(tmp_path):
    repo = _repo(tmp_path, {"rulebook.py": STRICT})
    _write(repo, "rulebook.py", LENIENT)
    result = _compare(repo, tmp_path)
    a = result["against"]
    assert a["status"] == "compared"
    assert _differing_texts(result) == ["12!"]
    assert result["target_status"][_texts(result).index("12!")] == "accepted"
    assert a["base_status"][_texts(result).index("12!")] == "rejected"
    report = bi.format_report(result)
    assert "Accepted now, rejected at HEAD" in report and "rejected (ValueError) at HEAD, now accepted" in report
    assert "not a bug by itself" in report


def test_a_branch_that_accepts_less_is_reported_as_narrowed(tmp_path):
    repo = _repo(tmp_path, {"rulebook.py": LENIENT})
    _write(repo, "rulebook.py", STRICT)
    result = _compare(repo, tmp_path)
    assert _differing_texts(result) == ["12!"]
    assert "Rejected now, accepted at HEAD" in bi.format_report(result)


def test_no_change_in_behaviour_says_so_and_lists_nothing(tmp_path):
    repo = _repo(tmp_path, {"rulebook.py": STRICT})
    result = _compare(repo, tmp_path)
    assert result["against"]["differing"] == []
    report = bi.format_report(result)
    assert "accept and reject the same edited inputs" in report and "Accepted now, rejected" not in report


def test_a_file_that_is_new_in_the_change_has_nothing_to_compare(tmp_path):
    repo = _repo(tmp_path, {"keep.txt": "x"})
    _write(repo, "rulebook.py", STRICT)
    result = _compare(repo, tmp_path)
    assert result["against"]["status"] == "new_file"
    assert "new in this change" in result["against"]["message"]


def test_a_base_that_cannot_be_loaded_is_an_error_not_nothing_to_compare(tmp_path):
    repo = _repo(tmp_path, {"rulebook.py": "def parse(text:\n"})
    _write(repo, "rulebook.py", STRICT)
    result = _compare(repo, tmp_path)
    assert result["against"]["status"] == "error"
    assert "could not be run as it was at HEAD" in result["against"]["message"]
    assert "SyntaxError" in result["against"]["message"]


def test_a_function_missing_at_the_base_says_it_may_be_new(tmp_path):
    repo = _repo(tmp_path, {"rulebook.py": STRICT})
    _write(repo, "rulebook.py", STRICT + "\n\ndef parse2(text):\n    return parse(text)\n")
    result = _compare(repo, tmp_path, target=os.path.join(str(repo), "rulebook.py") + ":parse2")
    assert result["against"]["status"] == "error"
    assert "new in this change" in result["against"]["message"]


def test_a_base_that_pulls_in_the_working_tree_is_refused(tmp_path, monkeypatch):
    leaky = textwrap.dedent('''\
        import os, sys
        sys.path.insert(0, os.environ["QIKLY_TEST_WORK"])
        import helper

        def parse(text):
            return helper.check(text)
    ''')
    repo = _repo(tmp_path, {"rulebook.py": leaky, "helper.py": "def check(text):\n    return 1\n"})
    monkeypatch.setenv("QIKLY_TEST_WORK", str(repo))
    result = _compare(repo, tmp_path)
    assert result["against"]["status"] == "error"
    assert "mix the two" in result["against"]["message"]


def test_a_target_loaded_from_outside_the_repository_is_refused(tmp_path):
    repo = _repo(tmp_path, {"keep.txt": "x"})
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    outside = _write(elsewhere, "rulebook.py", STRICT)
    with pytest.raises(bi.BadInputsError, match="not inside"):
        _compare(repo, tmp_path, target=outside + ":parse")


def test_a_src_layout_reached_through_pythonpath_compares_each_tree(tmp_path, monkeypatch):
    files = {"src/pkg/__init__.py": "", "src/pkg/rules.py": STRICT,
             "src/pkg/entry.py": "from pkg.rules import parse\n"}
    repo = _repo(tmp_path, files)
    _write(repo, "src/pkg/rules.py", LENIENT)
    monkeypatch.setenv("PYTHONPATH", os.path.join(str(repo), "src"))
    result = _compare(repo, tmp_path, target="pkg.entry:parse", sys_path=[])
    assert result["against"]["status"] == "compared"
    assert _differing_texts(result) == ["12!"]


def test_against_and_reference_cannot_be_given_together(tmp_path):
    words = ["target=a:b", "seeds=x", "reference=c:d", "against=HEAD"]
    with pytest.raises(bi.BadInputsError, match="cannot be used together"):
        bi.parse_spec(words, str(tmp_path))


def test_a_ref_with_a_slash_is_a_ref_not_a_path(tmp_path):
    runs = bi.parse_spec(["target=a:b", "seeds=x", "against=origin/main"], str(tmp_path))
    assert runs[0]["against"] == "origin/main"


def test_a_ref_git_does_not_know_is_a_clear_error(tmp_path):
    repo = _repo(tmp_path, {"rulebook.py": STRICT})
    with pytest.raises(bi.BadInputsError, match="git knows no commit called no-such-ref"):
        _compare(repo, tmp_path, against="no-such-ref")


def test_outside_a_git_repository_it_says_so(tmp_path):
    folder = tmp_path / "plain"
    folder.mkdir()
    target = _write(folder, "rulebook.py", STRICT) + ":parse"
    with pytest.raises(bi.BadInputsError, match="needs a git repository"):
        bi.run_bad_inputs(target, ["12"], ENTRIES, out_dir=str(tmp_path / "out"), against="HEAD",
                          where=str(folder), sys_path=[str(folder)])


def test_a_timeout_in_one_run_is_not_reported_as_a_change(tmp_path):
    slow = textwrap.dedent('''\
        import time

        def parse(text):
            if text.endswith("9"):
                time.sleep(30)
            text = text.rstrip("!")
            if not text.isdigit():
                raise ValueError("not digits")
            return int(text)
    ''')
    strict = "def parse(text):\n    if text != '12':\n        raise ValueError('no')\n    return 1\n"
    repo = _repo(tmp_path, {"rulebook.py": strict})
    _write(repo, "rulebook.py", slow)
    entries = ENTRIES[:1] + [{"name": "nine", "op": "insert", "where": "end", "text": "9"}]
    result = _compare(repo, tmp_path, entries=entries, timeout=1)
    assert _differing_texts(result) == ["12!"]
    assert [_texts(result)[k] for k in result["against"]["unsure"]] == ["129"]
    assert "not compared" in bi.format_report(result)


def test_a_difference_that_does_not_repeat_is_not_reported(tmp_path, monkeypatch):
    flaky = textwrap.dedent('''\
        import os

        def parse(text):
            marker = os.path.join(os.environ["QIKLY_TEST_STATE"], text.encode().hex())
            if os.path.exists(marker):
                raise ValueError("second time")
            open(marker, "w").close()
            return 1
    ''')
    always_no = "def parse(text):\n    raise ValueError('no')\n"
    repo = _repo(tmp_path, {"rulebook.py": always_no})
    _write(repo, "rulebook.py", flaky)
    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setenv("QIKLY_TEST_STATE", str(state))
    result = _compare(repo, tmp_path, entries=ENTRIES[:1])
    assert result["against"]["differing"] == []
    assert result["against"]["unstable"] == 1
    assert "not counted" in bi.format_report(result)


def test_a_changed_dependency_file_is_mentioned(tmp_path):
    repo = _repo(tmp_path, {"rulebook.py": STRICT, "requirements.txt": "one==1\n"})
    _write(repo, "requirements.txt", "one==2\n")
    result = _compare(repo, tmp_path)
    assert result["against"]["dependency_files"] == ["requirements.txt"]
    assert "Dependency files changed" in bi.format_report(result)


def test_both_runs_are_written_to_the_results_file(tmp_path):
    repo = _repo(tmp_path, {"rulebook.py": STRICT})
    _write(repo, "rulebook.py", LENIENT)
    result = _compare(repo, tmp_path)
    labels = {json.loads(line).get("pass") for line in open(result["results_path"], encoding="utf-8")}
    assert {"target", "base"} <= labels


def test_the_users_repository_index_and_git_folder_are_left_alone(tmp_path):
    repo = _repo(tmp_path, {"rulebook.py": STRICT})
    _write(repo, "rulebook.py", LENIENT)
    index = os.path.join(str(repo), ".git", "index")

    def snapshot():
        with open(index, "rb") as handle:
            digest = hashlib.sha256(handle.read()).hexdigest()
        return (digest, _git(repo, "status", "--porcelain"),
                os.path.isdir(os.path.join(str(repo), ".git", "worktrees")))
    before = snapshot()
    _compare(repo, tmp_path)
    assert snapshot() == before
    assert not [n for n in os.listdir(os.path.dirname(index)) if n.endswith(".index")]


def test_the_base_copy_is_removed_afterwards(tmp_path, monkeypatch):
    seen = []
    real = bi.tempfile.TemporaryDirectory

    class Spy(real):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            seen.append(self.name)
    monkeypatch.setattr(bi.tempfile, "TemporaryDirectory", Spy)
    repo = _repo(tmp_path, {"rulebook.py": STRICT})
    _compare(repo, tmp_path)
    against = [p for p in seen if "qikly-against-" in os.path.basename(p)]
    assert against and not any(os.path.exists(p) for p in against)
