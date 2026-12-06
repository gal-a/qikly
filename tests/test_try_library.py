"""
The try-a-library script and its list: the list is valid, the script keeps keys out of the
library's environment, and it reads qikly's JSON however much text surrounds it.

The script itself runs third-party code on purpose, so it is not run here; this checks the parts a
mistake would break quietly (an entry with no pinned commit, a key passed on to a library).
"""

import importlib.util
import re
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parent.parent / "tools"


@pytest.fixture(scope="module")
def tl():
    spec = importlib.util.spec_from_file_location("try_library", TOOLS / "try_library.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_entry_on_the_list_is_complete_and_pinned(tl):
    entries = tl.load_list()
    assert entries, "the list is empty"
    names = [entry["name"] for entry in entries]
    assert len(names) == len(set(n.lower() for n in names)), "a library is listed twice"
    for entry in entries:
        assert re.fullmatch(r"[0-9a-f]{40}", entry["commit"]), f"{entry['name']}: pin a full commit"
        assert entry["repo"].startswith("https://github.com/"), entry["name"]
        assert isinstance(entry["install"], list), entry["name"]
        assert 0 < int(entry["expected_minutes"]) <= 15, entry["name"]


def test_a_new_entry_missing_a_field_is_refused(tl, tmp_path):
    bad = tmp_path / "list.yaml"
    bad.write_text("- name: x\n  repo: https://github.com/a/b\n", encoding="utf-8")
    with pytest.raises(ValueError, match="missing"):
        tl.load_list(bad)


def test_keys_and_tokens_are_not_passed_to_the_library(tl):
    env = tl.clean_env(
        {
            "PATH": "/bin",
            "GEMINI_API_KEY": "a",
            "OPENAI_API_KEY": "b",
            "ANTHROPIC_API_KEY": "c",
            "GITHUB_TOKEN": "d",
            "MY_SERVICE_PASSWORD": "e",
            "HF_HOME": "f",
            "HOME": "/home/x",
        }
    )
    assert env["PATH"] == "/bin" and env["HOME"] == "/home/x"
    for gone in ("GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GITHUB_TOKEN"):
        assert gone not in env
    assert "MY_SERVICE_PASSWORD" not in env and "HF_HOME" not in env
    assert env["QIKLY_NO_LINKS"] == "1"


def test_the_json_is_found_among_other_output(tl):
    text = 'warming up\n{"status": "scored", "planted": 3, "caught": 2, "missed": 1}\ndone\n'
    assert tl.parse_json(text)["missed"] == 1
    with pytest.raises(ValueError):
        tl.parse_json("no document here")


def test_the_paste_block_says_what_was_run_and_what_it_found(tl):
    entry = {"name": "demo", "module": "demo.py"}
    document = {
        "status": "scored",
        "planted": 60,
        "caught": 54,
        "missed": 6,
        "misses": [{"file": "demo.py", "line": 7, "change": "int 0 -> 1"}],
    }
    block = tl.paste_block(entry, document, 42.4, "qikly --score demo.py", "a" * 40)
    assert "demo (commit aaaaaaa)" in block
    assert "60 faults planted, 54 caught, 6 missed, in 42 seconds" in block
    assert "demo.py:7  int 0 -> 1" in block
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
    (mine).mkdir()
    (mine / "keep.txt").write_text("a person's file", encoding="utf-8")
    with pytest.raises(SystemExit):
        tl.fresh_workdir(mine)
    assert (mine / "keep.txt").exists()
    empty = tmp_path / "empty"
    empty.mkdir()
    assert tl.fresh_workdir(empty) == empty
    (empty / "junk").write_text("x", encoding="utf-8")
    again = tl.fresh_workdir(empty)  # ours now, so it is cleared and made again
    assert not (again / "junk").exists() and (again / tl.MARKER).exists()
