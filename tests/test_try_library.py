"""
The try-a-library script and its list.

The list is the trust anchor: a pull request that edits an entry must not be able to make the
script do more than fetch one pinned library, so an entry is validated hard. The script also
keeps keys out of the library's environment and never deletes a folder it did not make. It runs
third-party code on purpose, so it is not run here; this checks what a mistake would break quietly.
"""

import importlib.util
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parent.parent / "tools"
GOOD = {
    "name": "demo",
    "repo": "https://github.com/someone/demo",
    "commit": "a" * 40,
    "module": "demo/core.py",
    "tests": "tests",
    "install": ["-e", "."],
    "expected_minutes": 3,
}


@pytest.fixture(scope="module")
def tl():
    spec = importlib.util.spec_from_file_location("try_library", TOOLS / "try_library.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_entry_on_the_list_is_valid(tl):
    entries = tl.load_list()
    assert entries, "the list is empty"
    names = [entry["name"].lower() for entry in entries]
    assert len(names) == len(set(names)), "a library is listed twice"


def test_a_good_entry_passes(tl):
    assert tl.validate_entry(dict(GOOD))["name"] == "demo"
    with_options = dict(
        GOOD,
        extra_requirements=["pytest-cov", "attrs==23.1.0"],
        flags=["--score-kinds", "all", "--score-exhaustive"],
    )
    assert tl.validate_entry(with_options)


@pytest.mark.parametrize(
    "change",
    [
        {"commit": ""},
        {"commit": "main"},
        {"commit": "abc1234"},
        {"commit": "A" * 40},
        {"repo": "http://github.com/a/b"},
        {"repo": "https://evil.example/a/b"},
        {"repo": "https://github.com/a/b; rm -rf ~"},
        {"repo": "-oProxyCommand=x"},
        {"name": "../escape"},
        {"name": "a/b"},
        {"name": ""},
        {"module": "../../etc/passwd"},
        {"module": "/abs/path.py"},
        {"module": "C:/abs/path.py"},
        {"module": "--help"},
        {"tests": "-p evil"},
        {"tests": "../tests"},
        {"install": ["--index-url", "http://127.0.0.1:9/simple", "."]},
        {"install": ["git+https://evil.example/x.git"]},
        {"install": ["-r", "requirements.txt"]},
        {"install": ["-e", ".", "--extra-index-url", "http://x"]},
        {"extra_requirements": ["--index-url", "http://127.0.0.1:9/simple"]},
        {"extra_requirements": ["https://evil.example/pkg.whl"]},
        {"extra_requirements": ["git+https://evil.example/pkg.git"]},
        {"extra_requirements": ["-r", "evil.txt"]},
        {"extra_requirements": ["pkg @ https://evil.example/pkg.whl"]},
        {"flags": ["--install-skill"]},
        {"flags": ["--pr-comment"]},
        {"flags": ["--force"]},
        {"flags": ["--score-kinds"]},
        {"flags": ["--score-kinds", "evil"]},
        {"flags": ["--artifacts-url", "http://x"]},
        {"faults": 0},
        {"faults": 5000},
        {"expected_minutes": 0},
        {"expected_minutes": 90},
        {"surprise": "field"},
    ],
)
def test_an_entry_that_could_do_more_than_name_a_library_is_refused(tl, change):
    with pytest.raises(ValueError):
        tl.validate_entry(dict(GOOD, **change))


@pytest.mark.parametrize("value", ["3.11", "3.10", "3.9"])
def test_a_quoted_min_python_is_accepted(tl, value):
    assert tl.validate_entry(dict(GOOD, min_python=value))["min_python"] == value
    assert tl.min_python_tuple(dict(GOOD, min_python=value)) == tuple(
        int(part) for part in value.split(".")
    )


@pytest.mark.parametrize("value", ["3", "3.x", "3.11.1", "2.7", "", ">=3.11", 3.1, 3.11])
def test_a_malformed_min_python_is_refused(tl, value):
    with pytest.raises(ValueError, match="min_python"):
        tl.validate_entry(dict(GOOD, min_python=value))


def test_an_entry_that_stops_before_download_on_an_old_python(tl, monkeypatch, capsys):
    import subprocess

    def no_download(*args, **kwargs):
        raise AssertionError("cloned or built an environment before stopping")

    # Every route to the network or to a new environment: the helpers, and the subprocess calls
    # they all end in, so the check holds whichever path a future change takes.
    for name in ("prepare", "fetch", "run"):
        monkeypatch.setattr(tl, name, no_download)
    monkeypatch.setattr(subprocess, "run", no_download)
    monkeypatch.setattr(subprocess, "Popen", no_download)
    monkeypatch.setattr(tl, "choose", lambda entries, name: dict(GOOD, min_python="99.0"))
    args = type(
        "Args",
        (),
        {"name": "demo", "workdir": None, "kinds": False, "mutmut": False, "keep": False},
    )()
    assert tl.cmd_try(args, []) == 1
    out = capsys.readouterr().out
    assert "needs Python 99.0 or newer" in out and "Nothing was downloaded" in out


def test_a_new_entry_missing_a_field_is_refused(tl, tmp_path):
    bad = tmp_path / "list.yaml"
    bad.write_text("- name: x\n  repo: https://github.com/a/b\n", encoding="utf-8")
    with pytest.raises(ValueError, match="missing"):
        tl.load_list(bad)


def test_only_the_allow_listed_environment_is_passed_on(tl):
    leaky = {
        "PATH": "/bin",
        "SYSTEMROOT": "C:/Windows",
        "LANG": "en_US.UTF-8",
        "LC_ALL": "C",
        "GEMINI_API_KEY": "a",
        "OPENAI_API_KEY": "b",
        "AWS_ACCESS_KEY_ID": "c",
        "AWS_PROFILE": "d",
        "AZURE_STORAGE_CONNECTION_STRING": "e",
        "AZURE_DEVOPS_EXT_PAT": "f",
        "SSH_AUTH_SOCK": "g",
        "MYSQL_PWD": "h",
        "DATABASE_URL": "i",
        "REDIS_URL": "j",
        "PIP_INDEX_URL": "k",
        "PIP_EXTRA_INDEX_URL": "l",
        "HTTPS_PROXY": "http://user:pass@proxy",
        "SENTRY_DSN": "m",
        "SLACK_WEBHOOK_URL": "n",
        "GIT_ASKPASS": "o",
        "DOCKER_AUTH_CONFIG": "p",
        "KUBECONFIG": "q",
        "GITHUB_TOKEN": "r",
        "TWINE_USERNAME": "s",
        "HOME": "/home/me",
    }
    env = tl.clean_env(leaky)
    assert env["PATH"] == "/bin" and env["SYSTEMROOT"] == "C:/Windows"
    assert env["LANG"] == "en_US.UTF-8" and env["LC_ALL"] == "C"
    for name in leaky:
        if name not in ("PATH", "SYSTEMROOT", "LANG", "LC_ALL"):
            assert name not in env, name
    assert "HOME" not in env
    assert env["QIKLY_NO_LINKS"] == "1" and env["GIT_TERMINAL_PROMPT"] == "0"


def test_a_proxy_goes_to_git_and_pip_only(tl):
    base = tl.clean_env({"PATH": "/bin"})
    assert "HTTPS_PROXY" not in base
    network = tl.with_proxy(base, {"HTTPS_PROXY": "http://proxy:8080", "PIP_INDEX_URL": "http://x"})
    assert network["HTTPS_PROXY"] == "http://proxy:8080"
    assert "PIP_INDEX_URL" not in network


def test_the_home_and_temporary_folders_are_moved_inside_the_work_folder(tl, tmp_path):
    env = tl.isolate_home(tl.clean_env({"PATH": "/bin"}), tmp_path)
    for name in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TMP", "TEMP"):
        assert Path(env[name]).is_relative_to(tmp_path), name
        assert Path(env[name]).is_dir()


def test_the_json_is_found_among_other_output(tl):
    text = 'warming {x}\n{"status": "scored", "planted": 3, "caught": 2, "missed": 1}\ndone {y}\n'
    assert tl.parse_json(text)["missed"] == 1
    with pytest.raises(ValueError):
        tl.parse_json("no document here {nor here}")


def test_the_paste_block_says_what_was_run_what_it_found_and_what_was_missed(tl, tmp_path):
    (tmp_path / "demo.py").write_text("x = 1\ny = 0\n", encoding="utf-8")
    entry = {"name": "demo", "module": "demo.py"}
    document = {
        "status": "scored",
        "planted": 60,
        "caught": 54,
        "missed": 6,
        "misses": [{"file": "demo.py", "line": 2, "change": "int 0 -> 1"}],
    }
    block = tl.paste_block(
        entry, document, 42.4, "qikly --score demo.py", "a" * 40, "0.6.9", tmp_path
    )
    assert "demo (commit aaaaaaa)" in block and "qikly 0.6.9" in block
    assert "60 faults planted, 54 caught, 6 missed, in 42 seconds" in block
    assert "demo.py:2  int 0 -> 1   | y = 0" in block
    none = tl.paste_block(entry, None, 1, "qikly --score demo.py", "a" * 40)
    assert "did not give a score" in none
    other = tl.paste_block(
        entry,
        {"status": "not_scored", "reason": "tests fail"},
        1,
        "qikly --score demo.py",
        "a" * 40,
    )
    assert "not_scored: tests fail" in other


def test_risky_imports_in_a_module_are_flagged(tl):
    flagged = tl.RISKY_IMPORTS.findall("import os\nimport socket\nfrom requests import get\n")
    assert sorted(flagged) == ["requests", "socket"]
    assert not tl.RISKY_IMPORTS.findall("import json\nfrom pathlib import Path\n")


def test_a_folder_the_script_did_not_make_is_never_deleted(tl, tmp_path):
    mine = tmp_path / "mine"
    mine.mkdir()
    (mine / "keep.txt").write_text("a person's file", encoding="utf-8")
    with pytest.raises(SystemExit):
        tl.fresh_workdir(mine)
    assert (mine / "keep.txt").exists()
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SystemExit):  # even an empty one: it is not ours until we made it
        tl.fresh_workdir(empty)
    new = tmp_path / "new"
    made = tl.fresh_workdir(new)
    (made / "junk").write_text("x", encoding="utf-8")
    again = tl.fresh_workdir(new)  # ours now, so it is cleared and made again
    assert not (again / "junk").exists() and (again / tl.MARKER).exists()
    tl.remove_tree(again)
    assert not new.exists()
