"""
The seed packs in docs/bad_input_seeds/.

A seed is the exact bytes of a file, so the rules here are about bytes: a
trailing newline, a carriage return or a byte order mark would silently become
part of every edited input.
"""

import os

import pytest

import qikly.bad_inputs as bi

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SEEDS = os.path.join(ROOT, "docs", "bad_input_seeds")
MAX_SEED_BYTES_IN_A_PACK = 2048
CR, LF, BOM = b"\r", b"\n", b"\xef\xbb\xbf"


def _packs():
    return sorted(n for n in os.listdir(SEEDS) if os.path.isdir(os.path.join(SEEDS, n)))


def _files(pack):
    folder = os.path.join(SEEDS, pack)
    return sorted(os.path.join(folder, n) for n in os.listdir(folder))


def test_there_are_packs_and_the_readme_lists_each():
    readme = open(os.path.join(SEEDS, "README.md"), encoding="utf-8").read()
    assert _packs()
    for pack in _packs():
        assert "[%s](%s/)" % (pack, pack) in readme, "%s is missing from the README table" % pack


@pytest.mark.parametrize("pack", _packs())
def test_every_pack_is_readable_by_the_tool_and_made_of_clean_seeds(pack):
    seeds = bi.read_seeds(os.path.join(SEEDS, pack))
    assert seeds
    for path in _files(pack):
        raw = open(path, "rb").read()
        name = "%s/%s" % (pack, os.path.basename(path))
        assert path.endswith(".txt"), name + ": seed files end in .txt"
        assert raw, name + " is empty"
        assert len(raw) <= MAX_SEED_BYTES_IN_A_PACK, name + " is larger than 2 KB"
        assert CR not in raw, name + " has a carriage return"
        assert not raw.endswith(LF), name + " ends with a newline, which becomes part of the seed"
        assert not raw.startswith(BOM), name + " starts with a byte order mark"
        raw.decode("utf-8")


@pytest.mark.parametrize("pack", _packs())
def test_the_starter_catalog_makes_edits_of_every_seed(pack):
    items = bi.starter_catalog()
    for seed in bi.read_seeds(os.path.join(SEEDS, pack)):
        assert bi.build_variants([seed], items), "no edited inputs for a seed in %s" % pack


def test_git_leaves_the_seed_bytes_alone():
    attributes = open(os.path.join(ROOT, ".gitattributes"), encoding="utf-8").read()
    assert "docs/bad_input_seeds/**/*.txt -text" in attributes
