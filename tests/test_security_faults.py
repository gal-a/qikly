"""Security faults come from the project's own calls and plant as extra faults."""

import json

import pytest

from qikly import cli
from qikly import extra_faults
from qikly import audit as audit_mod

FIXTURE = """\
import importlib
import urllib.request
import zipfile


def load(name):
    return importlib.import_module(name)


def fetch(url):
    return urllib.request.urlopen(url).read()


def unpack(archive, into):
    return zipfile.ZipFile(archive).extractall(into)
"""


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "fixture"
    root.mkdir()
    (root / "app.py").write_text(FIXTURE, encoding="utf-8")
    return root


def test_generate_swaps_the_first_argument_of_runtime_calls(project, capsys):
    assert audit_mod.audit(["output=faults", str(project)], project) == 0
    faults = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [fault["original"] for fault in faults] == [
        "importlib.import_module(name)",
        "urllib.request.urlopen(url)",
        "zipfile.ZipFile(archive).extractall(into)",
    ]
    assert [fault["replacement"] for fault in faults] == [
        'importlib.import_module("qikly_fault_mod")',
        'urllib.request.urlopen("https://qikly-fault.invalid")',
        'zipfile.ZipFile(archive).extractall("qikly_fault")',
    ]
    source = (project / "app.py").read_text(encoding="utf-8")
    for fault in faults:
        assert fault["file"] == "app.py"
        assert source.count(fault["original"]) == 1
        assert fault["why"]


def test_literal_first_arguments_are_left_alone(tmp_path, capsys):
    (tmp_path / "app.py").write_text(
        "import urllib.request\n"
        "def fetch():\n"
        '    return urllib.request.urlopen("https://example.org").read()\n',
        encoding="utf-8",
    )
    assert audit_mod.audit(["output=faults", str(tmp_path)], tmp_path) == 1
    assert "No swappable call" in capsys.readouterr().err


def test_generated_faults_are_plantable_extra_faults(project, tmp_path, capsys):
    assert audit_mod.audit(["output=faults", str(project)], project) == 0
    path = tmp_path / "faults.jsonl"
    path.write_text(capsys.readouterr().out, encoding="utf-8")
    entries = extra_faults.load(str(path))
    app = project / "app.py"
    candidates, refused = extra_faults.candidates(entries, [(app, "app.py")], str(project))
    assert refused == []
    assert len(candidates) == 3
    for _, _, _, family, mutant, described in candidates:
        assert family == extra_faults.FAMILY
        assert described["why"]
    mutants = [mutant for _, _, _, _, mutant, _ in candidates]
    assert any('importlib.import_module("qikly_fault_mod")' in m for m in mutants)
    assert any('urlopen("https://qikly-fault.invalid")' in m for m in mutants)
    assert any('extractall("qikly_fault")' in m for m in mutants)


def test_usage_errors_and_missing_folder(project, tmp_path, capsys):
    assert audit_mod.audit(["output=faults", "bad=key"], project) == 2
    assert "Unknown key" in capsys.readouterr().err
    assert audit_mod.audit(["output=faults", "a", "b"], project) == 2
    assert "Unexpected word" in capsys.readouterr().err
    assert audit_mod.audit(["output=faults", str(tmp_path / "absent")], str(tmp_path)) == 1


def test_subfolder_scan_keeps_paths_relative_to_the_invocation_folder(tmp_path, capsys):
    root = tmp_path / "repo"
    inner = root / "pkg" / "sub"
    inner.mkdir(parents=True)
    (inner / "app.py").write_text(
        "import importlib\ndef load(name):\n    return importlib.import_module(name)\n",
        encoding="utf-8",
    )
    assert audit_mod.audit(["output=faults", "pkg/sub"], str(root)) == 0
    fault = json.loads(capsys.readouterr().out.splitlines()[0])
    assert fault["file"] == "pkg/sub/app.py"


def test_requests_request_swaps_the_url_not_the_method(tmp_path, capsys):
    (tmp_path / "app.py").write_text(
        "import requests\n"
        "def call(method, url):\n"
        "    return requests.request(method, url)\n"
        "def call_kw(url):\n"
        '    return requests.request("GET", url=url)\n',
        encoding="utf-8",
    )
    assert audit_mod.audit(["output=faults", str(tmp_path)], tmp_path) == 0
    faults = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [fault["replacement"] for fault in faults] == [
        'requests.request(method, "https://qikly-fault.invalid")',
        'requests.request("GET", url="https://qikly-fault.invalid")',
    ]


def test_unicode_before_the_argument_does_not_corrupt_the_call(tmp_path, capsys):
    (tmp_path / "app.py").write_text(
        "import zipfile\n"
        "def unpack(archive, into):\n"
        '    return zipfile.ZipFile("café.zip").extractall(into)\n',
        encoding="utf-8",
    )
    assert audit_mod.audit(["output=faults", str(tmp_path)], tmp_path) == 0
    fault = json.loads(capsys.readouterr().out.splitlines()[0])
    assert fault["original"] == 'zipfile.ZipFile("café.zip").extractall(into)'
    assert fault["replacement"] == 'zipfile.ZipFile("café.zip").extractall("qikly_fault")'


def test_cli_prints_faults_and_refuses_combinations(project, monkeypatch, capsys):
    monkeypatch.setattr(cli, "INVOKED_FROM", str(project))
    monkeypatch.setenv("QIKLY_NO_VERSION_CHECK", "1")
    monkeypatch.setattr(cli.sys, "argv", ["qikly", "--audit", "output=faults", str(project)])
    assert cli.main() == 0
    faults = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert len(faults) == 3

    capsys.readouterr()
    monkeypatch.setattr(
        cli.sys, "argv", ["qikly", "--audit", "output=faults", str(project), "--json"]
    )
    assert cli.main() == 2
    assert "--json or output=faults, not both" in capsys.readouterr().err


@pytest.fixture(autouse=True)
def no_external_tools(monkeypatch):
    monkeypatch.setattr(audit_mod, "_third_party", lambda *_: pytest.fail("started tool"))


def test_export_honors_sink_filter(project, capsys):
    assert audit_mod.audit(["sink=extract", "output=faults"], project) == 0
    assert (
        json.loads(capsys.readouterr().out)["original"]
        == "zipfile.ZipFile(archive).extractall(into)"
    )


@pytest.mark.parametrize(
    ("call", "literal"),
    [
        ("importlib.util.spec_from_file_location(name, dest)", '"qikly_missing.py"'),
        ("importlib.util.spec_from_file_location('mod', location=dest)", '"qikly_missing.py"'),
        ("zipfile.ZipFile(src).extract(member, dest)", '"qikly_fault"'),
        ("tarfile.TarFile(src).extract(member, path=dest)", '"qikly_fault"'),
        ("zipfile.ZipFile.extract(archive, member, dest)", '"qikly_fault"'),
    ],
)
def test_export_changes_only_the_location_or_destination(tmp_path, capsys, call, literal):
    (tmp_path / "app.py").write_text(
        "import importlib.util, zipfile, tarfile\n" + call, encoding="utf-8"
    )
    assert audit_mod.audit(["output=faults"], tmp_path) == 0
    fault = json.loads(capsys.readouterr().out)
    assert fault["original"] == call
    assert fault["replacement"] == call.replace("dest", literal)


def test_skip_missing_literal_or_ambiguous_destinations(tmp_path, capsys):
    (tmp_path / "app.py").write_text(
        "import importlib.util, zipfile, tarfile\n"
        "importlib.util.spec_from_file_location(name)\n"
        "importlib.util.spec_from_file_location(name, 'fixed.py')\n"
        "zipfile.ZipFile(src).extract(member)\n"
        "tarfile.TarFile(src).extract(member, path='fixed')\n"
        "zipfile.ZipFile(src).extract(*args, member)\n"
        "zipfile.ZipFile.extract(archive, member)\n",
        encoding="utf-8",
    )
    assert audit_mod.audit(["output=faults"], tmp_path) == 1
    assert not capsys.readouterr().out
