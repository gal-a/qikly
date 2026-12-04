"""
The parser pairs in docs/bad_input_pairs/.

The compared libraries are not dependencies of qikly, so nothing here imports a
wrapper. The configs are read the way the command reads them.
"""

import ast
import os

import pytest

import qikly.bad_inputs as bi

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAIRS = os.path.join(ROOT, "docs", "bad_input_pairs")


def _stems():
    return sorted(n[:-5] for n in os.listdir(PAIRS) if n.endswith(".yaml"))


def test_every_config_has_a_wrapper_and_a_readme_row():
    readme = open(os.path.join(PAIRS, "README.md"), encoding="utf-8").read()
    assert _stems()
    wrappers = sorted(n[:-3] for n in os.listdir(PAIRS) if n.endswith(".py"))
    assert wrappers == _stems()
    for stem in _stems():
        assert "[%s.yaml](%s.yaml)" % (stem, stem) in readme
        assert "[%s.py](%s.py)" % (stem, stem) in readme


@pytest.mark.parametrize("stem", _stems())
def test_each_config_runs_the_pair_both_ways_on_real_seeds(stem):
    runs = bi.parse_spec([os.path.join(PAIRS, stem + ".yaml")], ROOT)
    assert len(runs) == 2
    first, second = runs
    assert (first["target"], first["reference"]) == (second["reference"], second["target"])
    assert first["target"] != first["reference"]
    tree = ast.parse(open(os.path.join(PAIRS, stem + ".py"), encoding="utf-8").read())
    defined = {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}
    for run in runs:
        assert bi.read_seeds(run["seeds"])
        path, _, function = run["target"].rpartition(":")
        assert os.path.samefile(path, os.path.join(PAIRS, stem + ".py"))
        assert function in defined
