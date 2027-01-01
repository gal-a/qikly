"""Check what real pytest collects, without running test bodies."""

import json
import sys

import pytest

from qikly import check_draft, cli


@pytest.fixture
def collect(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k nothing_matches")
    path = tmp_path / "test_cart.py"

    def run(source, *expected, plugins=None):
        path.write_text(source, encoding="utf-8")
        args = ["qikly", "--check-tests", path.name, *(f"case={case}" for case in expected)]
        if plugins:
            args.append(f"plugins={plugins}")
        monkeypatch.setattr(sys, "argv", args)
        code = cli.main()
        out, err = capsys.readouterr()
        assert "private" not in out + err
        return code, json.loads(out)

    return run


def test_exact_fixture_product_in_any_order(tmp_path, collect):
    (tmp_path / "pytest.ini").write_text(
        "[pytest]\naddopts = -k free\npython_functions = check_*\n"
    )
    (tmp_path / "conftest.py").write_text("""
import pytest
from pathlib import Path

@pytest.fixture(params=[1, 2], ids=["cash", "card"])
def payment(request):
    Path("ran").touch()
""")
    (tmp_path / "test_other.py").write_text("raise AssertionError('wrong file')")
    source = """
from pathlib import Path
import pytest

print("private", "test_cart.py::check_fake")

class TestCart:
    @pytest.mark.parametrize("price", [0, 1], ids=["free", "paid::one,price=1"])
    def check_total(self, payment, price):
        Path("ran").touch()
"""
    expected = [
        f"TestCart::check_total[{payment}-{price}]"
        for payment in ("card", "cash")
        for price in ("paid::one,price=1", "free")
    ]
    code, result = collect(source, *expected)
    assert code == 0, result
    assert sorted(result["collected"]) == sorted(expected)
    assert result["missing"] == result["extra"] == result["duplicates"] == []
    for name in ("ran", ".pytest_cache", "__pycache__"):
        assert not (tmp_path / name).exists()


def test_collection_uses_copy_filtered_environment_and_explicit_plugin(
    tmp_path, monkeypatch, collect
):
    monkeypatch.setenv("PRIVATE_TOKEN", "private")
    (tmp_path / "cart_plugin.py").write_text("""
def pytest_generate_tests(metafunc):
    metafunc.parametrize("price", [0], ids=["free"])
""")
    source = """
import os
from pathlib import Path

assert "PRIVATE_TOKEN" not in os.environ
assert os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] == "1"
Path("imported").touch()
def test_total(price): pass
"""
    code, result = collect(source, "test_total[free]", plugins="cart_plugin")
    assert code == 0, result
    assert not (tmp_path / "imported").exists()


def test_draft_outside_project_is_rejected(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (tmp_path / "test_outside.py").write_text("def test_one(): pass")
    assert check_draft.check("../test_outside.py", project, ["case=test_one"]) == 2


def test_equal_counts_can_hide_a_missing_case(collect):
    code, result = collect(
        """import pytest
@pytest.mark.parametrize("n", [1, 2], ids=["one", "two"])
def test_total(n): pass
""",
        "test_total[one]",
        "test_total[tw]",
    )
    assert code == 1
    assert result["missing"] == ["test_total[tw]"]
    assert result["extra"] == ["test_total[two]"]


def test_repeated_collected_id_is_a_mismatch(tmp_path, collect):
    (tmp_path / "conftest.py").write_text(
        "def pytest_collection_modifyitems(items): items.append(items[0])\n"
    )
    code, result = collect("def test_one(): pass", "test_one")
    assert code == 1
    assert result["duplicates"] == ["test_one"]
    assert result["extra"] == result["missing"] == []


def test_empty_collection_reports_missing_cases(collect):
    code, result = collect("def helper(): pass", "test_one")
    assert code == 1
    assert result["missing"] == ["test_one"]


def test_import_failure_is_a_collection_error(collect):
    code, result = collect("raise RuntimeError('private')", "test_one")
    assert code == 1
    assert result["error"] == "collection_failed"
    assert result["exception"] == "RuntimeError"
    assert "missing" not in result


def test_collection_error_overrides_an_exact_list(tmp_path, collect):
    (tmp_path / "conftest.py").write_text(
        "def pytest_collection_modifyitems(items): raise RuntimeError('private')\n"
    )
    code, result = collect("def test_one(): pass", "test_one")
    assert code == 1
    assert result["collected"] == ["test_one"]
    assert result["error"] == "collection_failed"


def test_skipped_module_is_a_collection_error(collect):
    code, result = collect(
        "import pytest\npytest.skip('private', allow_module_level=True)", "test_one"
    )
    assert code == 1
    assert result["error"] == "collection_skipped"


def test_timeout(collect, monkeypatch):
    monkeypatch.setattr(check_draft, "COLLECTION_TIMEOUT", 0.1)
    code, result = collect("import time; time.sleep(60)", "test_one")
    assert code == 1
    assert result["error"] == "timeout"


def test_default_py_file_stays_static(tmp_path, monkeypatch, capsys):
    path = tmp_path / "test_cart.py"
    path.write_text("from pathlib import Path\nPath('imported').touch()\ndef test_one(): pass")
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["qikly", "--check-tests", path.name])
    assert cli.main() == 0
    assert "No tests ran" in capsys.readouterr().out
    assert not (tmp_path / "imported").exists()


@pytest.mark.parametrize(
    "args",
    [
        ["test.py.txt", "case=test_one"],
        ["test.py", "case= "],
        ["test.py", "case"],
        ["test.py", "plugins=one"],
        ["test.py", "case=a", "plugins=no:two"],
        ["test.py", "case=a", "plugins=one,"],
        ["test.py", "case=a", "plugins=one", "plugins=two"],
        ["test.py", "test_one"],
        ["test.py", "case=a", "case=a"],
        ["test.py", "case=a", "cases=b"],
        ["test.py", "case=a", "--check-tests", "test.py"],
        ["test.py", "case=a", "--tasks", "PAID"],
        ["test.py", "case=a", "base=base", "patch=patch"],
        ["test.py", "base=base"],
        ["test.py", "case=a", "--version"],
    ],
)
def test_reject_invalid_arguments_before_import(tmp_path, monkeypatch, args):
    for name in ("test.py", "test.py.txt"):
        (tmp_path / name).write_text("from pathlib import Path; Path('imported').touch()")
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["qikly", "--check-tests", *args])
    try:
        code = cli.main()
    except SystemExit as error:
        code = error.code
    assert code == 2
    assert not (tmp_path / "imported").exists()
