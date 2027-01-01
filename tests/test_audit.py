"""Audit reports distinguish static candidates from isolated library checks."""

import json
import time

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
    assert emit["simple"] is False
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


def test_source_gen_isolated_checks_use_fixed_examples(tmp_path, capsys):
    (tmp_path / "app.py").write_text(
        "import importlib\n"
        "import pathlib\n"
        "def load(name):\n"
        "    return importlib.import_module(name)\n"
        "def emit(path, body):\n"
        "    return pathlib.Path(path).write_text(body, encoding='utf-8')\n",
        encoding="utf-8",
    )
    assert audit_mod.audit(["probes=auto", "json"], tmp_path) == 0
    report = json.loads(capsys.readouterr().out)
    assert [item["call"] for item in report["probes"]] == [
        "importlib.import_module",
        "pathlib.Path.write_text",
    ]
    assert [item["verdict"] for item in report["probes"]] == ["isolated check passed"] * 2
    assert all(hit["verdict"] == "static candidate" for hit in report["hits"])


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
        ["--audit", "probes=none", "--audit", "json"],
        ["--audit", "--audit", "probes=auto"],
        ["--audit", "probes=none", "probes=auto"],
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
    monkeypatch.setattr(audit_mod, "_run_probe", lambda *_: pytest.fail("started probe"))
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
    assert audit_mod.audit(["json", "probes=none"], project) == 0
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
    assert audit_mod.audit(["json"], tmp_path) == (0 if valid else 1)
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
    assert audit_mod.audit(["probes=auto", "json"], tmp_path) == 0
    report = json.loads(capsys.readouterr().out)
    hits = report["hits"]
    assert [item["verdict"] for item in report["probes"]] == ["isolated check passed"] * 2
    assert [item["call"] for item in report["probes"]] == ["re.compile", "urllib.request.urlopen"]
    assert all(hit["verdict"] == "static candidate" for hit in hits)
    assert [(hit["sink"], hit["call"]) for hit in hits] == [
        ("regex", "re.compile"),
        ("regex", "re.compile"),
        ("url-fetch", "urllib.request.urlopen"),
    ]


@pytest.mark.parametrize("words", [[], ["json"], ["probes=none", "json"]])
def test_static_cli_never_starts_a_probe(words, tmp_path, monkeypatch, capsys):
    app = tmp_path / "app.py"
    source = "def never(source):\n    return eval(source, dict())\n"
    app.write_text(source, encoding="utf-8")
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    monkeypatch.setattr(cli.sys, "argv", ["qikly", "--audit", *words])
    monkeypatch.setattr(audit_mod, "_run_probe", lambda *_: pytest.fail("started probe"))
    assert cli.main() == 0
    out = capsys.readouterr().out
    if "json" in words:
        report = json.loads(out)
        assert report["probes"] == []
        assert report["hits"][0]["verdict"] == "static candidate"
    else:
        assert "1 static candidate" in out
    assert list(tmp_path.iterdir()) == [app]
    assert app.read_text(encoding="utf-8") == source


def test_explicit_checks_are_separate_from_project_behavior(tmp_path, capsys):
    (tmp_path / "app.py").write_text(
        "import marshal\n"
        "def guarded(source):\n"
        "    if source != '1 + 1':\n"
        "        return None\n"
        "    return eval(source)\n"
        "def plain(source):\n"
        "    return eval(source)\n"
        "def unpack(data):\n"
        "    return marshal.loads(data)\n"
        "def nested(source):\n"
        "    return eval(source, dict())\n",
        encoding="utf-8",
    )
    assert audit_mod.audit(["probes=auto", "json"], tmp_path) == 0
    report = json.loads(capsys.readouterr().out)
    assert [hit["verdict"] for hit in report["hits"]] == ["static candidate"] * 3 + [
        "manual review"
    ]
    assert [item["call"] for item in report["probes"]] == ["eval", "marshal.loads"]
    for item in report["probes"]:
        assert item["verdict"] == "isolated check passed"
        assert "target" not in item
        assert "exec(" not in item["example"]
        assert "source" not in item["example"]
    text = audit_mod._format_report(report)
    assert "confirmed" not in text
    assert "Isolated checks: 2 passed" in text


@pytest.mark.parametrize(
    "body,expected",
    [
        ("assert True", "isolated check passed"),
        ("assert False", "isolated check failed"),
        ("raise RuntimeError()", "probe error"),
        ("import pytest; pytest.skip()", "probe error"),
        ("assert False\n    assert True", "probe error"),
        ("raise NameError()", "probe error"),
    ],
)
def test_probe_requires_call_evidence(body, expected, monkeypatch):
    monkeypatch.setenv("PYTEST_ADDOPTS", "--collect-only")
    assert audit_mod._run_probe(f"def test_probe():\n    {body}\n") == expected


def test_filtered_probe_environment(monkeypatch):
    monkeypatch.setenv("DUMMY_SECRET", "hidden")
    source = """def test_probe():
    import os
    from pathlib import Path
    assert 'DUMMY_SECRET' not in os.environ
    assert os.environ['PYTEST_DISABLE_PLUGIN_AUTOLOAD'] == '1'
    assert Path.cwd().name.startswith('qikly-audit-run-')
"""
    assert audit_mod._run_probe(source) == "isolated check passed"


def test_timeout_cleans_up_the_process_tree_and_workspace(tmp_path, monkeypatch):
    marker = tmp_path / "finished"
    ready = tmp_path / "ready"
    monkeypatch.setattr(audit_mod.tempfile, "tempdir", str(tmp_path))
    # Start the short timeout after the child is ready, even on slow CI machines.
    wait = audit_mod.subprocess.Popen.wait

    def wait_until_ready(proc, timeout=None):
        if timeout == audit_mod.PROBE_TIMEOUT:
            deadline = time.monotonic() + 15
            while not ready.exists() and time.monotonic() < deadline and proc.poll() is None:
                time.sleep(0.02)
            timeout = 0.05
        return wait(proc, timeout=timeout)

    monkeypatch.setattr(audit_mod.subprocess.Popen, "wait", wait_until_ready)
    child = (
        "from pathlib import Path; import time; "
        f"Path({str(ready)!r}).touch(); time.sleep(1); Path({str(marker)!r}).touch()"
    )
    source = f"""def test_probe():
    import subprocess, sys
    subprocess.run([sys.executable, "-I", "-c", {child!r}])
    assert True
"""
    assert audit_mod._run_probe(source) == "probe error"
    assert ready.exists()
    time.sleep(1.1)
    assert not marker.exists()
    assert not list(tmp_path.glob("qikly-audit-run-*"))
