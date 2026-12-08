# -*- coding: utf-8 -*-
"""
A module not saved as UTF-8 is scored on its faults alone.

Found 2026-12-09: a Latin-1 module with a test that checks its text scored
every fault as caught, because the planted copy held replacement characters.
"""

import json
import os
import subprocess
import sys

import pytest

from qikly import extra_faults, mutation_score
from qikly.source_text import read_source

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "src")
PRICING = os.path.join(ROOT, "docs", "examples", "pricing")

CODE = '# -*- coding: latin-1 -*-\nNAME = "café"\n\n\ndef big(n):\n    return n > 10\n'

# Checks the text and nothing about big, so every fault in big is a miss.
TESTS = """from mod import NAME, big


def test_name():
    assert NAME == "caf" + chr(233)


def test_big():
    big(1)
"""


@pytest.fixture
def project(tmp_path):
    (tmp_path / "mod.py").write_bytes(CODE.encode("latin-1"))
    (tmp_path / "test_mod.py").write_text(TESTS, encoding="utf-8")
    return tmp_path


def qikly(folder, *args):
    env = dict(os.environ, PYTHONPATH=SRC, QIKLY_NO_VERSION_CHECK="1", PYTHONUTF8="1")
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "qikly.cli",
            "--score",
            "mod.py",
            "--with-tests",
            "test_mod.py",
            *args,
        ],
        cwd=folder,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=300,
    )


def write_faults(folder, *pairs):
    lines = [
        json.dumps({"file": "mod.py", "original": a, "replacement": b, "why": "x"})
        for a, b in pairs
    ]
    (folder / "faults.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_the_declared_encoding_is_used(project):
    assert read_source(str(project / "mod.py")) == CODE


def test_a_latin_1_module_is_not_scored_as_all_caught(project):
    done = qikly(project)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "2 of 2 planted faults missed" in done.stdout


def test_an_extra_fault_in_a_latin_1_module_is_planted_in_that_encoding(project):
    write_faults(project, ("return n > 10", "return n > 99"))
    done = qikly(project, "--extra-faults", "faults.jsonl")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "Your extra faults: 0 of 1 caught, 1 missed." in done.stdout
    assert (project / "mod.py").read_bytes() == CODE.encode("latin-1")


def test_a_character_the_encoding_cannot_hold_is_refused(project):
    write_faults(project, ("return n > 10", 'return "€"'))
    planted, refused = extra_faults.candidates(
        extra_faults.load(project / "faults.jsonl"),
        [(str(project / "mod.py"), "mod.py")],
        str(project),
    )
    assert planted == [] and "encoding cannot hold" in refused[0][1]


@pytest.mark.parametrize("raw", [b"A = 1\n", b"A = 1\r\n", b"\xef\xbb\xbfA = 1\r\n"])
def test_an_extra_fault_changes_nothing_but_the_fault(tmp_path, monkeypatch, raw):
    """No byte-order mark added to a file without one, and line ends kept."""
    original, workspace = tmp_path / "mod.py", tmp_path / "copy"
    original.write_bytes(raw)
    workspace.mkdir()
    seen = []
    monkeypatch.setattr(
        mutation_score,
        "_suite_verdict",
        lambda *a, **k: seen.append((workspace / "mod.py").read_bytes()) or "pass",
    )
    text = read_source(str(original))
    candidate = (str(original), "mod.py", text, extra_faults.FAMILY, text.replace("1", "2"), {})
    mutation_score._plant_one(str(workspace), None, {}, candidate, 60)
    assert seen == [raw.replace(b"1", b"2")]


def test_every_line_of_the_example_fault_file_can_be_planted():
    entries = extra_faults.load(os.path.join(PRICING, "faults.jsonl"))
    planted, refused = extra_faults.candidates(
        entries, [(os.path.join(PRICING, "pricing.py"), "pricing.py")], PRICING
    )
    assert refused == [] and len(planted) == len(entries) >= 5


@pytest.mark.parametrize(
    "yours, said",
    [(0, "12 of 40 faults planted,"), (6, "12 of 40 faults planted (6 of the 40 are yours),")],
)
def test_the_progress_line_says_how_many_are_yours(capsys, yours, said):
    mutation_score._heartbeat(12, 40, 9, 0.0, 60.0, yours)
    assert said in capsys.readouterr().out
