# -*- coding: utf-8 -*-
"""
Things the recorder behind `--score-select` cannot see, each of which once made a
caught fault read as missed: the selected score must still catch it.

Every case builds a tiny project, scores it normally and with `select=True`,
and compares which faults were caught. They came from a review that built the
same projects and found the selected score missing what the normal one caught.
"""

import os

import pytest

from qikly import mutation_score as ms

PROJECTS = {
    "lambda_on_the_same_line": {
        "calc.py": ("def f(x, cb=None):\n    return (x * 2) if cb is None else cb(lambda y: y)\n"),
        "tests/test_calc.py": "from calc import f\n\n\ndef test_f():\n    assert f(3) == 6\n",
    },
    "upper_case_file_name": {
        "Calc.py": "def double(x):\n    return x * 2\n",
        "tests/test_calc.py": "from Calc import double\n\n\ndef test_it():\n    assert double(4) == 8\n",
    },
    "rootdir_inside_the_tests_folder": {
        "calc.py": "def double(x):\n    return x * 2\n",
        "tests/pytest.ini": "[pytest]\n",
        "tests/test_calc.py": "from calc import double\n\n\ndef test_it():\n    assert double(4) == 8\n",
    },
    "result_cached_by_an_earlier_test": {
        "calc.py": (
            "import functools\n\n\n@functools.lru_cache(maxsize=None)\n"
            "def table():\n    return {'a': 1 + 1}\n"
        ),
        "tests/test_calc.py": (
            "from calc import table\n\n\ndef test_a_first():\n    assert table() is not None\n\n\n"
            "def test_b_second():\n    assert table() == {'a': 2}\n"
        ),
    },
    "a_process_pool": {
        "calc.py": "def double(x):\n    return x * 2\n",
        "tests/test_calc.py": (
            "from concurrent.futures import ProcessPoolExecutor\n\n"
            "from calc import double\n\n\n"
            "def test_pool():\n"
            "    with ProcessPoolExecutor(max_workers=1) as pool:\n"
            "        assert pool.submit(double, 4).result() == 8\n"
        ),
    },
    "a_test_that_profiles": {
        "calc.py": "def double(x):\n    return x * 2\n\n\ndef triple(x):\n    return x * 3\n",
        "tests/test_calc.py": (
            "import cProfile\n\nfrom calc import double, triple\n\n\n"
            "def test_profiled():\n"
            "    profile = cProfile.Profile()\n    profile.enable()\n"
            "    assert double(4) == 8\n    profile.disable()\n\n\n"
            "def test_plain():\n    assert triple(2) == 6\n"
        ),
    },
}


def _build(root, files):
    for relative, text in files.items():
        path = os.path.join(root, *relative.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)


def _caught(result):
    return sorted((i["file"], i["change"]) for i in result["caught"])


@pytest.mark.parametrize("name", sorted(PROJECTS))
def test_the_selected_score_catches_what_a_normal_score_catches(tmp_path, name):
    files = PROJECTS[name]
    _build(str(tmp_path), files)
    module = [f for f in files if "/" not in f and f.endswith(".py")][0]
    target = ms.from_paths(str(tmp_path / module), str(tmp_path / "tests"))
    normal = ms.score(target, mutants=10, seed=0, workers=1)
    picked = ms.score(target, mutants=10, seed=0, workers=1, select=True)
    assert normal["caught"], "the normal score catches something here"
    assert _caught(picked) == _caught(normal)


def test_a_target_with_two_suite_folders_keeps_the_trace_of_both(tmp_path):
    _build(
        str(tmp_path),
        {
            "calc.py": "def double(x):\n    return x * 2\n\n\ndef triple(x):\n    return x * 3\n",
            "t1/test_a.py": "from calc import double\n\n\ndef test_a():\n    assert double(4) == 8\n",
            "t2/test_b.py": "from calc import triple\n\n\ndef test_b():\n    assert triple(2) == 6\n",
        },
    )
    target = ms.Target(
        "calc.py", [(str(tmp_path / "calc.py"), "calc.py")], ["t1", "t2"], str(tmp_path)
    )
    normal = ms.score(target, mutants=10, seed=0, workers=1)
    picked = ms.score(target, mutants=10, seed=0, workers=1, select=True)
    assert normal["caught"]
    assert _caught(picked) == _caught(normal)


def test_a_selection_that_finds_no_test_file_is_an_error_not_a_pass(tmp_path):
    target = ms.Target("a.py", [(str(tmp_path / "a.py"), "a.py")], ["tests"], str(tmp_path))
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    verdict = ms._suite_verdict(str(tmp_path), target, {}, only_files=["gone/test_x.py"])
    assert verdict == "error"
