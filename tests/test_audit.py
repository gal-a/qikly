"""The audit lists static candidates without running project code."""

import json
import os
import subprocess

import pytest

from qikly import audit as audit_mod
from qikly import cli


FIXTURE = """\
import zlib


def run(source):
    eval(source)


class Box:
    def unpack(self, data):
        return zlib.decompress(data)


def constant():
    return eval("1 + 1")
"""


@pytest.fixture(autouse=True)
def no_installed_tools(monkeypatch):
    monkeypatch.setattr(audit_mod.shutil, "which", lambda name: None)


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "fixture"
    root.mkdir()
    (root / "app.py").write_text(FIXTURE, encoding="utf-8")
    (root / "__pycache__").mkdir()
    (root / "__pycache__" / "ignored.py").write_text("eval(source)\n", encoding="utf-8")
    return root


def test_scan_finds_sinks_with_lines_targets_and_literal_flags(project):
    hits, _ = audit_mod.scan_project(project)
    assert [(h["file"], h["line"], h["sink"]) for h in hits] == [
        ("app.py", 5, "eval"),
        ("app.py", 10, "decompress"),
        ("app.py", 14, "eval"),
    ]
    first, bomb, literal = hits
    assert first["target"] == "run"
    assert first["argnames"] == ["source"]
    assert first["nonliteral"] is True
    assert first["segment"] == "eval(source)"
    assert bomb["target"] == "Box.unpack"
    assert bomb["argnames"] == ["data"]
    assert bomb["nonliteral"] is True
    assert literal["target"] == "constant"
    assert literal["argnames"] == []
    assert literal["nonliteral"] is False


def test_from_imported_and_renamed_calls_resolve_to_their_catalog_sink(tmp_path):
    root = tmp_path / "alias"
    root.mkdir()
    (root / "app.py").write_text(
        "from urllib.request import urlopen\n"
        "import subprocess as sp\n"
        "\n"
        "\n"
        "def fetch(url):\n"
        "    return urlopen(url).read()\n"
        "\n"
        "\n"
        "def run(cmd):\n"
        "    return sp.run(cmd, shell=True)\n",
        encoding="utf-8",
    )
    hits, _ = audit_mod.scan_project(root)
    by_sink = {h["sink"]: h for h in hits}
    # Bare name from a from-import resolves to the dotted catalog entry.
    assert by_sink["url-fetch"]["line"] == 6
    assert by_sink["url-fetch"]["segment"] == "urlopen(url)"
    assert by_sink["url-fetch"]["target"] == "fetch"
    # A renamed module import resolves through the dotted head.
    assert by_sink["process"]["line"] == 10
    assert by_sink["process"]["target"] == "run"


def test_source_gen_sink_covers_assembled_source_and_loading(tmp_path):
    root = tmp_path / "gen"
    root.mkdir()
    (root / "app.py").write_text(
        "import importlib\n"
        "from pathlib import Path\n"
        "\n"
        "\n"
        "def emit(name, body):\n"
        "    Path(name + '.py').write_text(f'value = {body}\\n', encoding='utf-8')\n"
        "\n"
        "\n"
        "def load(name):\n"
        "    return importlib.import_module(name)\n",
        encoding="utf-8",
    )
    hits, _ = audit_mod.scan_project(root)
    assert [(h["line"], h["sink"], h["call"]) for h in hits] == [
        (6, "source-gen", "pathlib.Path.write_text"),
        (10, "source-gen", "importlib.import_module"),
    ]
    emit, load = hits
    assert emit["target"] == "emit"
    assert emit["nonliteral"] is True
    # An f-string argument is neither a name nor a constant.
    assert emit["argnames"] == []
    assert load["target"] == "load"
    assert load["nonliteral"] is True
    assert load["argnames"] == ["name"]


def test_source_gen_names_resolve_through_imports(tmp_path):
    (tmp_path / "app.py").write_text(
        "from importlib import import_module\n"
        "import importlib.util\n"
        "import pathlib\n"
        "def run(name):\n"
        "    return import_module(name)\n"
        "def locate(path):\n"
        "    return importlib.util.spec_from_file_location('mod', path)\n"
        "def write(path):\n"
        "    return pathlib.Path(path).write_bytes(b'example')\n",
        encoding="utf-8",
    )
    hits, _ = audit_mod.scan_project(tmp_path)
    assert [(h["line"], h["call"]) for h in hits] == [
        (5, "importlib.import_module"),
        (7, "importlib.util.spec_from_file_location"),
        (9, "pathlib.Path.write_bytes"),
    ]


def test_unknown_word_or_key_is_a_usage_error(project, capsys):
    assert audit_mod.audit([str(project), "sink=nope"], str(project)) == 2
    assert "Unknown sink" in capsys.readouterr().err
    assert audit_mod.audit([str(project), "probes=maybe"], str(project)) == 2
    assert "probes" in capsys.readouterr().err
    assert audit_mod.audit([str(project), "wat=1"], str(project)) == 2
    assert "Unknown key" in capsys.readouterr().err


def test_missing_folder_or_no_python_files_exits_1(tmp_path, capsys):
    assert audit_mod.audit([str(tmp_path / "absent")], str(tmp_path)) == 1
    empty = tmp_path / "empty"
    empty.mkdir()
    assert audit_mod.audit([str(empty)], str(tmp_path)) == 1
    assert "No .py files" in capsys.readouterr().err


def test_third_party_is_silent_when_tools_are_absent_or_broken(project, monkeypatch):
    monkeypatch.setattr(audit_mod.shutil, "which", lambda name: None)
    assert audit_mod._third_party(project) == []

    monkeypatch.setattr(audit_mod.shutil, "which", lambda name: "/bin/tool")

    def broken(*args, **kwargs):
        return audit_mod.subprocess.CompletedProcess(args, 2, "not json", "")

    monkeypatch.setattr(audit_mod.subprocess, "run", broken)
    assert audit_mod._third_party(project) == []


def test_audit_cannot_be_combined_with_a_paid_command(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    monkeypatch.setenv("QIKLY_NO_VERSION_CHECK", "1")
    monkeypatch.setattr(cli.sys, "argv", ["qikly", "--audit", str(tmp_path), "--tasks", "X"])
    assert cli.main() == 2
    assert "--audit" in capsys.readouterr().err


@pytest.mark.parametrize(
    "args",
    [
        ["--audit", "--audit", "--json"],
        ["--audit", "json"],
        ["--audit", ".", "json"],
        ["--audit", "probes=auto"],
        ["--audit", "probes=none"],
        ["--json", "--audit", "output=faults"],
        ["--audit", "output=faults", "--json"],
        ["--audit", "output=faults", "output=faults"],
        ["--audit", "sink=extract", "sink=eval"],
        ["--audit", "--version"],
        ["--version", "--audit"],
        ["--version", "--au=."],
    ],
)
def test_reject_ambiguous_audit_before_scanning(args, project, monkeypatch, capsys):
    monkeypatch.setattr(cli, "INVOKED_FROM", str(project))
    monkeypatch.setattr(cli.sys, "argv", ["qikly", *args])
    monkeypatch.setattr(audit_mod, "scan_project", lambda *_: pytest.fail("scanned"))
    monkeypatch.setattr(audit_mod, "_third_party", lambda *_: pytest.fail("started tool"))
    if "--version" in args:
        with pytest.raises(SystemExit) as exc:
            cli.main()
        assert exc.value.code == 2
    else:
        assert cli.main() == 2
    assert capsys.readouterr().err


def test_no_implicit_semgrep_registry_scan(project, monkeypatch):
    monkeypatch.setenv("QIKLY_NO_VERSION_CHECK", "1")
    monkeypatch.setattr(audit_mod.shutil, "which", lambda name: name if name == "semgrep" else None)
    monkeypatch.setattr(audit_mod.subprocess, "run", lambda *a, **kw: pytest.fail("started tool"))
    assert audit_mod.audit([], project) == 0


def test_offline_tools_keep_original_rule_ids(project, monkeypatch, capsys):
    rules = project / ".semgrep.yml"
    rules.write_text("rules: []\n", encoding="utf-8")
    monkeypatch.setenv("DUMMY_SECRET", "hidden")
    monkeypatch.setenv("SEMGREP_RULES", "auto")
    monkeypatch.setenv("SEMGREP_APP_TOKEN", "private")
    monkeypatch.setattr(audit_mod.shutil, "which", lambda name: name)
    ids = ["B301", "B102", "unmapped"]

    def run(cmd, **kwargs):
        assert "DUMMY_SECRET" not in kwargs["env"]
        key = "test_id"
        if cmd[0] == "semgrep":
            assert cmd[cmd.index("--config") + 1] == str(rules)
            assert "--metrics=off" in cmd and "--disable-version-check" in cmd
            assert not any(name.startswith("SEMGREP_") for name in kwargs["env"])
            key = "check_id"
        data = {"results": [{key: code} for code in ids]}
        return audit_mod.subprocess.CompletedProcess(cmd, 0, json.dumps(data), "")

    monkeypatch.setattr(audit_mod.subprocess, "run", run)
    assert audit_mod.audit([], project, as_json=True) == 0
    report = json.loads(capsys.readouterr().out)
    assert [item["rule"] for item in report["third_party"]] == ids * 2
    text = audit_mod._format_report(report)
    for code in ids:
        assert text.count(f"[{code}]") == 2


@pytest.mark.parametrize("valid,broken", [(False, True), (True, True), (True, False)])
def test_scan_coverage_and_status(tmp_path, valid, broken, capsys):
    if valid:
        (tmp_path / "good.py").write_text("x = 1\n", encoding="utf-8")
    if broken:
        (tmp_path / "bad.py").write_text("def incomplete(", encoding="utf-8")
    assert audit_mod.audit([], tmp_path, as_json=True) == (0 if valid else 1)
    report = json.loads(capsys.readouterr().out)
    assert report["hits"] == []
    assert report["scan"] == {
        "parsed": int(valid),
        "skipped": int(broken),
        "omissions": [{"file": "bad.py", "reason": "SyntaxError"}] if broken else [],
    }
    text = audit_mod._format_report(report)
    assert f"{int(valid)} parsed, {int(broken)} skipped" in text
    assert ("Skipped bad.py (SyntaxError)" in text) == broken


def test_imports_are_local_and_override_builtins(tmp_path, capsys):
    (tmp_path / "app.py").write_text(
        "from re import compile\n"
        "pattern = compile('x')\n"
        "def first(value):\n"
        "    import re as lib\n"
        "    return lib.compile(value)\n"
        "def second(value):\n"
        "    import urllib.request as lib\n"
        "    return lib.urlopen(value)\n",
        encoding="utf-8",
    )
    assert audit_mod.audit([], tmp_path, as_json=True) == 0
    report = json.loads(capsys.readouterr().out)
    hits = report["hits"]
    assert all(hit["verdict"] == "static candidate" for hit in hits)
    assert [(hit["sink"], hit["call"]) for hit in hits] == [
        ("regex", "re.compile"),
        ("regex", "re.compile"),
        ("url-fetch", "urllib.request.urlopen"),
    ]


@pytest.mark.parametrize("words", [[], ["--json"]])
def test_static_cli_does_not_run_project_code(words, tmp_path, monkeypatch, capsys):
    app = tmp_path / "app.py"
    source = "raise RuntimeError()\ndef never(source):\n    return eval(source, dict())\n"
    app.write_text(source, encoding="utf-8")
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    monkeypatch.setattr(cli.sys, "argv", ["qikly", "--audit", *words])
    monkeypatch.setattr(
        audit_mod.subprocess, "run", lambda *a, **kw: pytest.fail("started subprocess")
    )
    assert cli.main() == 0
    out = capsys.readouterr().out
    if "--json" in words:
        report = json.loads(out)
        assert "probes" not in report
        assert report["hits"][0]["verdict"] == "static candidate"
    else:
        assert "1 static candidate" in out
    assert list(tmp_path.iterdir()) == [app]
    assert app.read_text(encoding="utf-8") == source


def test_deep_attribute_chain_does_not_stop_the_scan(tmp_path):
    source = "import os\nos" + ".a" * 1200 + ".system()\nos.system(command)\n"
    (tmp_path / "app.py").write_text(source, encoding="utf-8")
    hits, scan = audit_mod.scan_project(tmp_path)
    assert scan["parsed"] == 1
    assert [(hit["call"], hit["line"]) for hit in hits] == [("os.system", 3)]


def test_symlink_is_omitted_before_reading_or_invoking_tools(
    project, tmp_path, monkeypatch, capsys
):
    outside = tmp_path / "outside.py"
    outside.write_text("import importlib\nimportlib.import_module(name)\n", encoding="utf-8")
    link = project / "linked.py"
    try:
        link.symlink_to(outside)
    except OSError as error:
        pytest.skip(f"symlinks unavailable: {error}")
    read = audit_mod.read_source

    def read_inside(path):
        assert path == str(project / "app.py")
        return read(path)

    commands = []

    def run(cmd, **kwargs):
        commands.append(cmd)
        return audit_mod.subprocess.CompletedProcess(cmd, 0, "{}", "")

    (project / ".semgrep.yml").write_text("rules: []\n", encoding="utf-8")
    monkeypatch.setattr(audit_mod, "read_source", read_inside)
    monkeypatch.setattr(audit_mod.shutil, "which", lambda name: name)
    monkeypatch.setattr(audit_mod.subprocess, "run", run)
    assert audit_mod.audit([], project, as_json=True) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["scan"] == {
        "parsed": 1,
        "skipped": 1,
        "omissions": [{"file": "linked.py", "reason": "symlink"}],
    }
    assert [cmd[0] for cmd in commands] == ["bandit", "semgrep"]
    for cmd in commands:
        assert str(project / "app.py") in cmd
        assert not {str(link), str(outside), str(project)}.intersection(cmd)

    assert audit_mod.audit(["output=faults"], project) == 1
    output = capsys.readouterr()
    assert not output.out
    assert "Skipped linked.py (symlink)" in output.err
    assert len(commands) == 2


def _link_folder(link, target):
    """A folder symlink, or a junction on Windows where symlinks need more rights."""
    try:
        os.symlink(target, link, target_is_directory=True)
        return
    except (OSError, NotImplementedError) as error:
        if os.name != "nt":
            pytest.skip(f"folder links unavailable: {error}")
    made = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, text=True
    )
    if made.returncode:
        pytest.skip(f"folder links unavailable: {made.stderr or made.stdout}")


def test_linked_folder_is_skipped_and_its_files_are_not_read(project, tmp_path):
    outside = tmp_path / "outside_dir"
    outside.mkdir()
    (outside / "evil.py").write_text("import os\nos.system(command)\n", encoding="utf-8")
    _link_folder(project / "linked_dir", outside)
    hits, scan = audit_mod.scan_project(project)
    assert all("linked_dir" not in str(hit["file"]) for hit in hits)
    assert {"file": "linked_dir", "reason": "linked folder"} in scan["omissions"]
    assert scan["parsed"] == 1


def test_bare_json_word_points_to_the_flag(tmp_path, capsys):
    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")
    assert audit_mod.audit(["json"], tmp_path) == 2
    assert "--json" in capsys.readouterr().err


def test_a_folder_named_json_is_a_project(tmp_path, capsys):
    folder = tmp_path / "json"
    folder.mkdir()
    (folder / "app.py").write_text("x = 1\n", encoding="utf-8")
    assert audit_mod.audit(["json"], tmp_path, as_json=True) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["project"] == str(folder.resolve())
