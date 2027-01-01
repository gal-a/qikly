"""
`--audit`: a deterministic sink scan plus generated pytest probes.

These pin the pieces that are easy to get quietly wrong: a literal-only call is
not a candidate, a probe only runs when one was asked for, the eval probe
leaves its marker and is reported confirmed end to end, and optional
third-party tools never break an audit when they are absent or noisy.
"""

import json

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


def test_a_hit_with_name_args_gets_a_probe(project):
    hit = next(h for h in audit_mod.scan_project(project)[0] if h["sink"] == "eval")
    source = audit_mod.PROBE_EMITTERS["eval"](hit)
    assert "def test_probe():" in source
    assert "eval('eval(source)', ns)" in source


def test_probes_none_runs_no_probes(project, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(
        audit_mod, "_run_probe", lambda source, folder: calls.append(source) or "confirmed"
    )
    assert audit_mod.audit([str(project), "probes=none"], str(project)) == 0
    assert calls == []
    out = capsys.readouterr().out
    assert "no probe" in out
    assert "confirmed" not in out.split("Summary:")[0]


def test_probes_auto_runs_emitted_probes_once_per_eligible_hit(project, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(
        audit_mod, "_run_probe", lambda source, folder: calls.append(source) or "confirmed"
    )
    assert audit_mod.audit([str(project), "sink=eval"], str(project)) == 0
    assert len(calls) == 1
    assert "def test_probe():" in calls[0]


def test_end_to_end_eval_probe_is_reported_confirmed(project, capsys):
    assert audit_mod.audit([str(project), "sink=eval", "probes=auto"], str(project)) == 0
    out = capsys.readouterr().out
    assert "[eval]" in out
    assert "app.py:5" in out
    assert "confirmed" in out
    assert "Summary: 1 confirmed" in out


def test_end_to_end_json_report(project, monkeypatch, capsys):
    monkeypatch.setattr(audit_mod, "_third_party", lambda folder: [])
    assert audit_mod.audit([str(project), "probes=none", "json"], str(project)) == 0
    report = json.loads(capsys.readouterr().out)
    assert set(report) == {"project", "hits", "third_party", "scan"}
    assert len(report["hits"]) == 3
    assert all("verdict" in hit for hit in report["hits"])
    assert report["third_party"] == []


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
    assert audit_mod.audit(["probes=none"], project) == 0


def test_offline_tools_keep_original_rule_ids(project, monkeypatch, capsys):
    rules = project / ".semgrep.yml"
    rules.write_text("rules: []\n", encoding="utf-8")
    monkeypatch.setenv("SEMGREP_RULES", "auto")
    monkeypatch.setenv("SEMGREP_APP_TOKEN", "private")
    monkeypatch.setattr(audit_mod.shutil, "which", lambda name: name)
    ids = ["B301", "B102", "unmapped"]

    def run(cmd, **kwargs):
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
    assert audit_mod.audit(["probes=none", "json"], tmp_path) == 0
    hits = json.loads(capsys.readouterr().out)["hits"]
    assert [(hit["sink"], hit["call"]) for hit in hits] == [
        ("regex", "re.compile"),
        ("regex", "re.compile"),
        ("url-fetch", "urllib.request.urlopen"),
    ]
