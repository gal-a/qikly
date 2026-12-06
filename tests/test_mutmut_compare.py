"""
The mutmut comparison of tools/try_library.py: the configuration it writes, the time cap that stops a run,
the items it makes for reading, and that those items never say which tool listed them.
mutmut itself is not run here (it runs a library's tests thousands of times); these cover the parts a
mistake would break quietly.
"""

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

TOOLS = Path(__file__).resolve().parent.parent / "tools"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def mc():
    return _load("mutmut_compare")


@pytest.fixture(scope="module")
def blind():
    return _load("_blind_items")


@pytest.mark.parametrize(
    "module, expected",
    [
        ("tinydb/table.py", "tinydb"),
        ("src/marshmallow/validate.py", "src"),
        ("xmltodict.py", "xmltodict.py"),
        ("gin/config_parser.py", "gin"),
    ],
)
def test_the_source_path_follows_the_layout(mc, module, expected):
    assert mc.source_path_for(module) == expected


def test_the_config_names_the_module_the_tests_and_what_to_copy(mc, tmp_path):
    for name in ("tinydb", "tests", "docs", ".git", "venv", "mutants", "__pycache__"):
        (tmp_path / name).mkdir()
    (tmp_path / "setup.py").write_text("", encoding="utf-8")
    cfg = mc.config_for(tmp_path, "tinydb/table.py", "tests/test_a.py tests/test_b.py")
    assert cfg["source_paths"] == ["tinydb"] and cfg["only_mutate"] == ["tinydb/table.py"]
    assert cfg["pytest_add_cli_args_test_selection"] == ["tests/test_a.py", "tests/test_b.py"]
    assert cfg["also_copy"] == ["docs", "setup.py", "tests"]


def test_the_config_is_appended_to_pyproject_and_refused_when_one_exists(mc, tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'x'\n", encoding="utf-8")
    mc.write_config(tmp_path, "pkg/mod.py", "tests")
    text = (tmp_path / "pyproject.toml").read_text(encoding="utf-8")
    assert text.startswith("[project]") and "[tool.mutmut]" in text and '"pkg/mod.py"' in text
    with pytest.raises(ValueError, match="already has"):
        mc.write_config(tmp_path, "pkg/mod.py", "tests")


def test_without_a_pyproject_the_config_goes_to_setup_cfg(mc, tmp_path):
    (tmp_path / "pkg").mkdir()
    mc.write_config(tmp_path, "pkg/mod.py", "tests")
    text = (tmp_path / "setup.cfg").read_text(encoding="utf-8")
    assert "[mutmut]" in text and "only_mutate =" in text and "    pkg/mod.py" in text
    with pytest.raises(ValueError, match="already has"):
        mc.write_config(tmp_path, "pkg/mod.py", "tests")


def test_the_copy_leaves_out_git_and_old_results(mc, tmp_path):
    clone = tmp_path / "clone"
    (clone / ".git").mkdir(parents=True)
    (clone / "mutants").mkdir()
    (clone / "pkg").mkdir()
    (clone / "pkg" / "a.py").write_text("x = 1\n", encoding="utf-8")
    mc.copy_project(clone, tmp_path / "copy")
    assert (tmp_path / "copy" / "pkg" / "a.py").exists()
    assert (
        not (tmp_path / "copy" / ".git").exists() and not (tmp_path / "copy" / "mutants").exists()
    )


def test_a_command_over_the_cap_is_stopped_and_one_under_it_is_not(mc, tmp_path):
    slow = mc.run_capped(
        [sys.executable, "-c", "import time; time.sleep(60)"], 1, tmp_path / "a.log", tmp_path, None
    )
    assert slow["capped"] is True and slow["returncode"] is None and slow["seconds"] < 30
    fast = mc.run_capped(
        [sys.executable, "-c", "print('done')"], 30, tmp_path / "b.log", tmp_path, None
    )
    assert fast["capped"] is False and fast["returncode"] == 0
    assert "done" in (tmp_path / "b.log").read_text()


def test_a_project_that_already_has_mutmut_settings_stops_the_comparison(mc, tmp_path):
    clone = tmp_path / "clone"
    (clone / "pkg").mkdir(parents=True)
    (clone / "pyproject.toml").write_text("[tool.mutmut]\n", encoding="utf-8")
    entry = {"name": "demo", "module": "pkg/mod.py", "tests": "tests"}
    fake_run = lambda *a, **k: SimpleNamespace(returncode=0)  # noqa: E731
    with pytest.raises(RuntimeError, match="already has"):
        mc.compare(
            clone,
            "python",
            "mutmut",
            entry,
            {},
            tmp_path / "work",
            {},
            {},
            tmp_path / "out",
            run=fake_run,
        )


SOURCE = "def f(x):\n    if x > 0:\n        return x\n    return 0\n"


def _qikly_miss(blind):
    mutant, applied = blind.qm.make_mutant(SOURCE, 0, "arithmetic")
    assert mutant is not None
    description = applied.rsplit(", line", 1)[0]
    return {"family": "arithmetic", "line": 2, "change": description}


def _mutmut_survivor(replace_with):
    diff = (
        "--- a/m.py\n+++ b/m.py\n@@ -1,4 +1,4 @@\n def f(x):\n-    if x > 0:\n+    if "
        + replace_with
        + ":\n         return x\n     return 0\n"
    )
    return {"mutant": "x_f__mutmut_1", "line": None, "diff": diff}


def test_the_items_never_say_which_tool_listed_them(blind):
    items, sizes = blind.build(
        SOURCE, "demo", [_qikly_miss(blind)], [_mutmut_survivor("x < 0")], 1, 6
    )
    text = blind.render(items, "m.py").lower()
    assert "qikly" not in text and "mutmut" not in text
    assert sizes["qikly"][1] == 1 and sizes["mutmut"][1] == 1


def test_the_same_change_from_both_tools_is_one_item_with_both_in_the_key(blind):
    miss = _qikly_miss(blind)
    same = "x >= 0" if "=" in miss["change"] else "x < 0"
    items, _ = blind.build(SOURCE, "demo", [miss], [_mutmut_survivor(same)], 1, 6)
    tools = sorted(t for _, data in items for t in data["tools"])
    assert tools == ["mutmut", "qikly"]


def test_the_draw_is_repeatable_and_shuffled_by_seed(blind):
    survivors = [_mutmut_survivor(f"x != {n}") for n in range(8)]
    for n, survivor in enumerate(survivors):
        survivor["mutant"] = f"x_f__mutmut_{n + 1}"
    first, _ = blind.build(SOURCE, "demo", [], survivors, 7, 6)
    again, _ = blind.build(SOURCE, "demo", [], survivors, 7, 6)
    assert [k for k, _ in first] == [k for k, _ in again]
    assert len(first) <= 6


def test_main_writes_the_items_and_the_key_in_separate_files(blind, tmp_path):
    source = tmp_path / "m.py"
    source.write_text(SOURCE, encoding="utf-8")
    doc = tmp_path / "doc.json"
    doc.write_text(json.dumps({"misses": [_qikly_miss(blind)]}), encoding="utf-8")
    survivors = tmp_path / "s.json"
    survivors.write_text(json.dumps([_mutmut_survivor("x < 0")]), encoding="utf-8")
    out = tmp_path / "out"
    blind.main(str(source), "demo", str(doc), str(survivors), str(out), "5", "6")
    items = (out / "items.md").read_text(encoding="utf-8")
    key = json.loads((out / "key.json").read_text(encoding="utf-8"))
    assert "Item 1" in items and "Item 1" in key["tools_by_item"]
    assert "qikly" not in items.lower() and "mutmut" not in items.lower()


def test_a_miss_on_a_line_with_two_identical_sites_is_left_out_and_counted(blind):
    source = "def f(y):\n    return 0 if y else 0\n"
    spans = blind.qm.site_spans(source, "arithmetic")
    sites = [i for i in range(blind.qm.count_sites(source, "arithmetic")) if spans[i][0] == 2]
    assert len(sites) >= 2, "the example needs two sites on one line"
    _, applied = blind.qm.make_mutant(source, sites[0], "arithmetic")
    description = applied.rsplit(", line", 1)[0]
    pool, ambiguous = blind.qikly_pool(
        source, [{"family": "arithmetic", "line": 2, "change": description}]
    )
    assert pool == [] and ambiguous == 1


def test_a_miss_with_one_possible_site_is_kept(blind):
    pool, ambiguous = blind.qikly_pool(SOURCE, [_qikly_miss(blind)])
    assert len(pool) == 1 and ambiguous == 0
