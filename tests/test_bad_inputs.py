# -*- coding: utf-8 -*-
"""
`--bad-inputs`: break valid inputs mechanically and see what the code accepts.

These pin the parts that are easy to get quietly wrong: what counts as
accepted (returning normally, and nothing else), that a hang or a crash costs
one input and is never read as accepted, that catalog regexes run in a
subprocess with a time limit, that an input two entries produce is counted
once, and that the report never calls anything a bug without a reference.
Nothing here needs a model or a network.
"""
import json
import os
import textwrap

import pytest

from qikly import bad_inputs as bi
from qikly import cli


def _write(path, text):
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return str(path)


# --------------------------------------------------------------------------
# The catalog
# --------------------------------------------------------------------------

def test_the_starter_catalog_is_valid_unique_and_all_report_only():
    items = bi.starter_catalog()
    assert len(items) == 121
    bi.check_catalog(items)
    assert len({i["name"] for i in items}) == len(items)
    # No rule says an edited input is invalid for EVERY format, so none of the
    # generic families may claim to know.
    assert {i["expected"] for i in items} == {"report_only"}


def test_the_starter_catalog_on_a_fixed_seed_does_not_drift():
    variants = bi.build_variants(["a = 1\n"], bi.starter_catalog())
    assert len(variants) == 99


@pytest.mark.parametrize("entry,fragment", [
    ("not a mapping", "mapping"),
    ({"op": "delete", "regex": "x"}, "no name"),
    ({"name": "n", "op": "shuffle"}, "op must be"),
    ({"name": "n", "op": "insert"}, "needs where"),
    ({"name": "n", "op": "delete"}, "needs a regex"),
    ({"name": "n", "op": "delete", "regex": "("}, "does not compile"),
    ({"name": "n", "op": "delete", "regex": "x", "expected": "maybe"}, "expected must be"),
    ({"name": "n", "op": "delete", "regex": "x", "text": 3}, "text must be"),
])
def test_an_unusable_entry_says_why(entry, fragment):
    assert fragment in bi.entry_problem(entry)


def test_check_catalog_names_every_problem_and_repeated_names():
    items = [{"name": "a", "op": "delete", "regex": "x"},
             {"name": "a", "op": "delete", "regex": "y"},
             {"name": "b", "op": "shuffle"}]
    with pytest.raises(bi.BadInputsError) as caught:
        bi.check_catalog(items)
    message = str(caught.value)
    assert "used twice" in message and "entry b" in message


def test_a_catalog_file_loads_as_a_list_or_under_entries(tmp_path):
    entry = {"name": "zero", "op": "insert", "where": "start", "text": "0"}
    as_list = _write(tmp_path / "a.yaml", json.dumps([entry]))
    as_map = _write(tmp_path / "b.json", json.dumps({"entries": [entry]}))
    assert bi.load_catalog(as_list) == [entry] == bi.load_catalog(as_map)
    _write(tmp_path / "bad.yaml", "just: a mapping")
    with pytest.raises(bi.BadInputsError):
        bi.load_catalog(str(tmp_path / "bad.yaml"))
    with pytest.raises(bi.BadInputsError):
        bi.load_catalog(str(tmp_path / "missing.yaml"))


# --------------------------------------------------------------------------
# The four operations
# --------------------------------------------------------------------------

def _entry(op, **more):
    base = {"name": "e", "op": op, "regex": "", "text": ""}
    base.update(more)
    return base


def test_each_operation_edits_what_it_says():
    seed = "a=b"
    assert bi.apply_entry(seed, _entry("insert", where="start", text="X")) == ["Xa=b"]
    assert bi.apply_entry(seed, _entry("insert", where="end", text="X")) == ["a=bX"]
    assert bi.apply_entry(seed, _entry("insert", where="before", regex="=", text="X")) == ["aX=b"]
    assert bi.apply_entry(seed, _entry("insert", where="after", regex="=", text="X")) == ["a=Xb"]
    assert bi.apply_entry(seed, _entry("replace", regex="=", text=":")) == ["a:b"]
    assert bi.apply_entry(seed, _entry("delete", regex="=")) == ["ab"]
    assert bi.apply_entry(seed, _entry("duplicate", regex="=")) == ["a==b"]


def test_an_edit_that_changes_nothing_is_not_a_variant():
    assert bi.apply_entry("a", _entry("replace", regex="a", text="a")) == []
    assert bi.apply_entry("a", _entry("insert", where="end", text="")) == []


def test_matches_are_capped_and_the_first_ones_win():
    seed = "x" * 50
    got = bi.apply_entry(seed, _entry("delete", regex="x"))
    assert len(got) == bi.CAP_PER_SEED_PER_ENTRY
    assert all(len(g) == 49 for g in got)


def test_an_input_two_entries_make_is_one_variant_attributed_to_both():
    items = [{"name": "first", "op": "delete", "regex": "="},
             {"name": "second", "op": "replace", "regex": "=", "text": ""}]
    variants = bi.build_variants(["a=b"], items)
    assert len(variants) == 1
    assert variants[0]["text"] == "ab" and variants[0]["entries"] == [0, 1]


def test_a_catalog_regex_that_backtracks_is_stopped_not_waited_for():
    items = [{"name": "bad", "op": "delete", "regex": "(a+)+$"}]
    with pytest.raises(bi.BadInputsError) as caught:
        bi.build_in_subprocess(["a" * 60 + "!"], items, timeout=3)
    assert "took longer" in str(caught.value)


def test_too_many_edited_inputs_is_refused(monkeypatch):
    monkeypatch.setattr(bi, "MAX_VARIANTS", 5)
    with pytest.raises(bi.BadInputsError):
        bi.build_variants(["abcdefghij"], [{"name": "d", "op": "delete", "regex": "."}])


# --------------------------------------------------------------------------
# Seeds
# --------------------------------------------------------------------------

def test_seeds_from_a_folder_are_sorted_and_a_bom_is_dropped(tmp_path):
    (tmp_path / "s").mkdir()
    _write(tmp_path / "s" / "b.txt", "two")
    with open(tmp_path / "s" / "a.txt", "wb") as handle:
        handle.write(b"\xef\xbb\xbfone")
    assert bi.read_seeds(str(tmp_path / "s")) == ["one", "two"]


def test_bad_seeds_are_refused_with_a_reason(tmp_path):
    with pytest.raises(bi.BadInputsError):
        bi.read_seeds(str(tmp_path / "nowhere"))
    (tmp_path / "empty").mkdir()
    with pytest.raises(bi.BadInputsError):
        bi.read_seeds(str(tmp_path / "empty"))
    with open(tmp_path / "bin", "wb") as handle:
        handle.write(b"\xff\xfe\x00")
    with pytest.raises(bi.BadInputsError) as caught:
        bi.read_seeds(str(tmp_path / "bin"))
    assert "UTF-8" in str(caught.value)


# --------------------------------------------------------------------------
# Running the code under test
# --------------------------------------------------------------------------

TARGET = textwrap.dedent('''
    import os, time

    class Result:
        def check(self):
            raise ValueError("lazy rejection")

    def parse(text):
        print("noise on stdout that must not break the protocol")
        if text.endswith("?"):
            raise ValueError("no")
        if text.endswith("K"):
            raise KeyError("odd")
        if text.endswith("X"):
            os._exit(7)
        if text.endswith("H"):
            time.sleep(60)
        return text

    def lazy(text):
        return Result() if text.endswith("?") else text

    def strict(text):
        if not text.endswith("!"):
            raise ValueError("reference rejects")
''')

ENTRIES = [{"name": "bang", "op": "insert", "where": "end", "text": "!"},
           {"name": "question", "op": "insert", "where": "end", "text": "?"},
           {"name": "key", "op": "insert", "where": "end", "text": "K"},
           {"name": "exit", "op": "insert", "where": "end", "text": "X"},
           {"name": "zed", "op": "insert", "where": "end", "text": "Z"},
           {"name": "hang", "op": "insert", "where": "end", "text": "H"}]


def _target(tmp_path):
    return _write(tmp_path / "toy.py", TARGET) + ":parse"


def test_every_outcome_is_told_apart_and_none_is_called_accepted_by_mistake(tmp_path):
    result = bi.run_bad_inputs(_target(tmp_path), ["ok"], ENTRIES, timeout=2,
                               out_dir=str(tmp_path / "out"))
    got = dict(zip([v["text"] for v in result["variants"]], result["target_status"]))
    assert got == {"ok!": "accepted", "ok?": "rejected", "okK": "other_error",
                   "okX": "crashed", "okZ": "accepted", "okH": "timeout"}
    assert result["aborted"] is False


def test_results_are_written_to_a_file_as_they_arrive(tmp_path):
    result = bi.run_bad_inputs(_target(tmp_path), ["ok"], ENTRIES[:3], timeout=2,
                               out_dir=str(tmp_path / "out"))
    lines = [json.loads(l) for l in open(result["results_path"], encoding="utf-8")]
    assert [l["text"] for l in lines if "variant" in l] == ["ok!", "ok?", "okK"]
    assert [l["status"] for l in lines if l.get("pass") == "target"] == [
        "accepted", "rejected", "other_error"]


def test_the_default_output_folder_is_new_every_time_and_not_in_the_project(tmp_path):
    a = bi.run_bad_inputs(_target(tmp_path), ["ok"], ENTRIES[:1])
    b = bi.run_bad_inputs(_target(tmp_path), ["ok"], ENTRIES[:1])
    assert a["out_dir"] != b["out_dir"]
    assert not os.path.abspath(a["out_dir"]).startswith(os.path.abspath(os.getcwd()) + os.sep)


def test_a_hook_that_raises_counts_as_rejected(tmp_path):
    target = _write(tmp_path / "toy.py", TARGET) + ":lazy"
    result = bi.run_bad_inputs(target, ["ok"], ENTRIES[:2], after=".check", timeout=2)
    got = dict(zip([v["text"] for v in result["variants"]], result["target_status"]))
    assert got["ok?"] == "rejected" and got["ok!"] == "other_error"


def test_the_reject_names_decide_what_rejected_means(tmp_path):
    only_key = bi.run_bad_inputs(_target(tmp_path), ["ok"], ENTRIES[:3], reject=("KeyError",), timeout=2)
    got = dict(zip([v["text"] for v in only_key["variants"]], only_key["target_status"]))
    assert got == {"ok!": "accepted", "ok?": "other_error", "okK": "rejected"}


def test_a_target_that_cannot_be_loaded_is_a_clear_error(tmp_path):
    with pytest.raises(bi.BadInputsError) as caught:
        bi.run_bad_inputs("no_such_module_anywhere:f", ["ok"], ENTRIES[:1], timeout=2)
    assert "Could not load" in str(caught.value)
    with pytest.raises(bi.BadInputsError):
        bi.run_bad_inputs("nocolon", ["ok"], ENTRIES[:1], timeout=2)


def test_too_many_crashes_stop_the_run_instead_of_running_forever(tmp_path, monkeypatch):
    monkeypatch.setattr(bi, "MAX_WORKER_RESTARTS", 2)
    crash = _write(tmp_path / "crash.py", "import os\ndef f(t):\n    os._exit(3)\n") + ":f"
    entries = [{"name": "d", "op": "delete", "regex": "."}]
    result = bi.run_bad_inputs(crash, ["abcdef"], entries, timeout=2)
    assert result["aborted"] is True
    assert set(result["target_status"]) == {"crashed", "not_run"}


# --------------------------------------------------------------------------
# The report
# --------------------------------------------------------------------------

def test_without_a_reference_nothing_is_called_a_bug(tmp_path):
    result = bi.run_bad_inputs(_target(tmp_path), ["ok"], ENTRIES[:3], timeout=2)
    report = bi.format_report(result)
    assert "nothing below is called a bug" in report
    assert "candidate" not in report.lower()
    assert "bang: 1" in report and "'ok!'" in report


def test_with_a_reference_only_what_it_rejects_is_a_candidate(tmp_path):
    result = bi.run_bad_inputs(_target(tmp_path), ["ok"], ENTRIES[:1] + ENTRIES[4:5], timeout=2,
                               reference=_write(tmp_path / "toy.py", TARGET) + ":strict")
    report = bi.format_report(result)
    assert "candidates, not bugs" in report
    assert "zed: 1" in report and "bang" not in report.split("candidates")[1]


def test_a_catalog_entry_that_says_reject_is_marked_in_the_report(tmp_path):
    entries = [dict(ENTRIES[0], expected="reject")]
    result = bi.run_bad_inputs(_target(tmp_path), ["ok"], entries, timeout=2)
    assert "[catalog says reject]" in bi.format_report(result)


def test_the_module_never_touches_acceptance_criteria():
    """
    Standalone, it reads no task and no criteria, so the withholding invariant
    cannot be touched by it. Deriving "must reject" from criteria is a
    different feature with its own tests.
    """
    source = open(bi.__file__, encoding="utf-8").read().lower()
    assert "acceptance_criteria" not in source and "task_file" not in source


# --------------------------------------------------------------------------
# The command line
# --------------------------------------------------------------------------

def _main(argv, monkeypatch):
    monkeypatch.setattr("sys.argv", ["qikly"] + argv)
    return cli.main()


COMPANIONS = [["--bad-inputs-target", "toy:parse"], ["--bad-inputs-seeds", "s"],
              ["--bad-inputs-reject", "ValueError"], ["--bad-inputs-after", ".x"],
              ["--bad-inputs-reference", "toy:strict"], ["--bad-inputs-catalog", "c.yaml"],
              ["--bad-inputs-timeout", "3"]]


@pytest.mark.parametrize("argv", COMPANIONS)
def test_a_companion_option_alone_explains_itself_and_stops(argv, monkeypatch, capsys):
    code = _main(argv, monkeypatch)
    err = capsys.readouterr().err
    assert code == 2
    assert argv[0] in err and "--bad-inputs" in err and "goes with" in err


def test_bad_inputs_needs_a_target_and_seeds(monkeypatch, capsys):
    assert _main(["--bad-inputs"], monkeypatch) == 2
    assert "--bad-inputs-target and --bad-inputs-seeds" in capsys.readouterr().err
    assert _main(["--bad-inputs", "--bad-inputs-target", "toy:parse"], monkeypatch) == 2


def test_a_timeout_below_one_is_refused(monkeypatch, capsys):
    code = _main(["--bad-inputs", "--bad-inputs-target", "t:f", "--bad-inputs-seeds", "s",
                  "--bad-inputs-timeout", "0"], monkeypatch)
    assert code == 2 and "whole number of seconds" in capsys.readouterr().err


def test_a_bad_catalog_or_seeds_stops_with_a_message_not_a_traceback(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    code = _main(["--bad-inputs", "--bad-inputs-target", "t:f",
                  "--bad-inputs-seeds", "nowhere"], monkeypatch)
    assert code == 1 and "Seeds not found" in capsys.readouterr().err


def test_the_command_runs_end_to_end_and_changes_nothing_in_the_project(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    _write(tmp_path / "toy.py", TARGET)
    (tmp_path / "samples").mkdir()
    _write(tmp_path / "samples" / "one.txt", "ok")
    _write(tmp_path / "extra.yaml", json.dumps([{"name": "bang", "op": "insert", "where": "end", "text": "!"}]))
    before = sorted(os.listdir(tmp_path))
    code = _main(["--bad-inputs", "--bad-inputs-target", "toy:parse", "--bad-inputs-seeds", "samples",
                  "--bad-inputs-catalog", "extra.yaml", "--bad-inputs-timeout", "2"], monkeypatch)
    out = capsys.readouterr().out
    assert code == 0
    assert "distinct edited inputs" in out and "nothing below is called a bug" in out
    assert sorted(os.listdir(tmp_path)) == before


# --------------------------------------------------------------------------
# Community catalogs (docs/bad_input_catalogs)
# --------------------------------------------------------------------------

CATALOG_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "docs", "bad_input_catalogs")


def _catalog_files():
    return sorted(os.path.join(CATALOG_DIR, n) for n in os.listdir(CATALOG_DIR)
                  if n.endswith((".yaml", ".yml", ".json")))


def test_there_is_a_catalog_folder_with_at_least_one_catalog():
    assert _catalog_files()


@pytest.mark.parametrize("path", _catalog_files())
def test_every_community_catalog_is_valid_and_keeps_its_examples(path):
    """
    The rule for adding a family: the entry parses, its example is what it
    produces, and nothing claims `reject` without a maintainer deciding it. The
    last is a rule about this folder, not about the format: a user's own
    catalog may say reject about their own rules.
    """
    items = bi.load_catalog(path)
    bi.check_catalog(items)
    for item in items:
        assert item.get("expected", "report_only") == "report_only", (
            "%s: %s says reject. Leave the default until a reference rejects every edited input "
            "the entry makes, and a maintainer upgrades it." % (os.path.basename(path), item["name"]))
        assert item.get("example"), "%s: %s has no example" % (os.path.basename(path), item["name"])
        example = item["example"]
        assert example["result"] in bi.apply_entry(example["seed"], item), (
            "%s: %s does not produce its own example" % (os.path.basename(path), item["name"]))


# --------------------------------------------------------------------------
# Found by the audit of the first version
# --------------------------------------------------------------------------

def _statuses(result):
    return dict(zip([v["text"] for v in result["variants"]], result["target_status"]))


def test_output_at_import_time_or_straight_to_fd_1_cannot_corrupt_the_results(tmp_path):
    noisy = _write(tmp_path / "noisy.py", textwrap.dedent('''
        import os
        print(1)
        os.write(1, b"junk without a newline")
        def parse(text):
            os.write(1, b"x")
            os.write(2, b"y")
            return text
    ''')) + ":parse"
    result = bi.run_bad_inputs(noisy, ["ok"], ENTRIES[:2], timeout=5)
    assert _statuses(result) == {"ok!": "accepted", "ok?": "accepted"}


def test_how_long_the_import_takes_is_not_charged_to_the_first_input(tmp_path):
    slow = _write(tmp_path / "slow.py", textwrap.dedent('''
        import time
        time.sleep(3)
        def parse(text):
            return text
    ''')) + ":parse"
    result = bi.run_bad_inputs(slow, ["ok"], ENTRIES[:1], timeout=1)
    assert _statuses(result) == {"ok!": "accepted"}


def test_a_file_called_like_a_standard_module_does_not_replace_it(tmp_path):
    (tmp_path / "lib").mkdir()
    target = _write(tmp_path / "lib" / "re.py", "def parse(t):\n    import re\n    return re.compile('x')\n") + ":parse"
    result = bi.run_bad_inputs(target, ["ok"], ENTRIES[:1], timeout=5)
    assert _statuses(result) == {"ok!": "accepted"}


def test_the_target_runs_in_a_temporary_folder_so_it_cannot_write_into_the_project(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    toy = _write(tmp_path / "toy.py", "def parse(t):\n    open('side_effect.txt', 'w').write(t)\n    return t\n")
    monkeypatch.chdir(project)
    result = bi.run_bad_inputs(toy + ":parse", ["ok"], ENTRIES[:1], timeout=5)
    assert _statuses(result) == {"ok!": "accepted"}
    assert os.listdir(project) == []


def test_pythonpath_entries_reach_the_worker(tmp_path, monkeypatch):
    (tmp_path / "lib").mkdir()
    _write(tmp_path / "lib" / "libmod.py", "def parse(t):\n    return t\n")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "lib"))
    result = bi.run_bad_inputs("libmod:parse", ["ok"], ENTRIES[:1], timeout=5)
    assert _statuses(result) == {"ok!": "accepted"}


def test_crlf_and_nul_in_a_seed_survive_to_the_target(tmp_path):
    seed = "a\r\nb\x00c\r\n"
    echo = _write(tmp_path / "echo.py", "def parse(t):\n    if chr(0) not in t or chr(13) + chr(10) not in t:\n"
                  "        raise KeyError(repr(t))\n    return t\n") + ":parse"
    result = bi.run_bad_inputs(echo, [seed], ENTRIES[:1], timeout=5)
    assert [v["text"] for v in result["variants"]] == [seed + "!"]
    assert result["target_status"] == ["accepted"]


def test_a_seed_that_is_too_big_is_refused(tmp_path):
    big = _write(tmp_path / "big.txt", "x" * (bi.MAX_SEED_BYTES + 1))
    with pytest.raises(bi.BadInputsError) as caught:
        bi.read_seeds(big)
    assert "larger than" in str(caught.value)


def test_the_example_shows_the_edit_even_at_the_end_of_a_long_seed(tmp_path):
    seed = "a" * 240
    entries = [{"name": "nul at end", "op": "insert", "where": "end", "text": "\x00"}]
    result = bi.run_bad_inputs(_target(tmp_path), [seed], entries, timeout=5)
    report = bi.format_report(result)
    assert "\\x00" in report and "..." in report


def test_a_reference_that_never_ran_cleanly_is_said_so_and_not_reported_as_clean(tmp_path):
    broken = _write(tmp_path / "ref.py", "def check(a, b):\n    return None\n") + ":check"
    result = bi.run_bad_inputs(_target(tmp_path), ["ok"], ENTRIES[:2], timeout=5, reference=broken)
    report = bi.format_report(result)
    assert "other error 2" in report and "WARNING: the reference did not run cleanly" in report


def test_a_reference_that_rejects_nothing_is_flagged(tmp_path):
    lenient = _write(tmp_path / "ref.py", "def check(t):\n    return t\n") + ":check"
    result = bi.run_bad_inputs(_target(tmp_path), ["ok"], ENTRIES[:2], timeout=5, reference=lenient)
    assert "the reference rejected nothing" in bi.format_report(result)


def test_a_stopped_run_says_so_in_the_report(tmp_path, monkeypatch):
    monkeypatch.setattr(bi, "MAX_WORKER_RESTARTS", 2)
    crash = _write(tmp_path / "crash.py", "import os\ndef f(t):\n    os._exit(3)\n") + ":f"
    result = bi.run_bad_inputs(crash, ["abcdef"], [{"name": "d", "op": "delete", "regex": "."}], timeout=5)
    assert "Stopped early" in bi.format_report(result)


def test_a_worker_is_not_left_running_when_loading_fails(tmp_path):
    with pytest.raises(bi.BadInputsError):
        bi.run_bad_inputs("no_such_module_anywhere:f", ["ok"], ENTRIES[:1], timeout=5)


def test_bad_inputs_cannot_be_combined_with_another_mode(monkeypatch, capsys):
    code = _main(["--validate", "--bad-inputs", "--bad-inputs-target", "t:f",
                  "--bad-inputs-seeds", "s"], monkeypatch)
    assert code == 2 and "cannot be combined with --validate" in capsys.readouterr().err


# --------------------------------------------------------------------------
# The report when the target accepts almost everything, and a long list
# --------------------------------------------------------------------------

def test_a_target_that_accepts_nearly_everything_gets_a_notice_and_no_long_list(tmp_path):
    never_raises = _write(tmp_path / "lenient.py", "def parse(t):\n    return t\n") + ":parse"
    result = bi.run_bad_inputs(never_raises, ["Alice <alice@example.com>"], bi.starter_catalog(), timeout=5)
    report = bi.format_report(result)
    assert "accepted nearly every edited input" in report
    assert "may signal that by returning a value" in report
    assert "Accepted edited inputs by family" not in report
    assert "left out" in report
    assert len(report.splitlines()) < 20


def test_a_small_run_does_not_trigger_the_notice(tmp_path):
    # Fewer than ACCEPTS_ALMOST_ALL_MIN_VARIANTS edited inputs: a ratio of a handful says nothing.
    never_raises = _write(tmp_path / "lenient.py", "def parse(t):\n    return t\n") + ":parse"
    result = bi.run_bad_inputs(never_raises, ["ok"], ENTRIES[:2], timeout=5)
    assert "accepted nearly every" not in bi.format_report(result)


def test_a_long_family_list_is_cut_and_says_how_many_more(tmp_path):
    # 20 entries, so 20 families of accepted inputs from the seed "ok"; every edit of the seed "bad" is rejected,
    # which keeps the accepted share at half, below the notice for a target that accepts nearly everything.
    entries = [{"name": "family %02d" % i, "op": "insert", "where": "end", "text": chr(65 + i)} for i in range(20)]
    picky = _write(tmp_path / "picky.py",
                   "def parse(t):\n    if t.startswith('bad'):\n        raise ValueError(t)\n") + ":parse"
    result = bi.run_bad_inputs(picky, ["ok", "bad"], entries, timeout=5)
    report = bi.format_report(result)
    assert "accepted nearly every" not in report
    assert report.count("  family ") == bi.MAX_FAMILIES_SHOWN
    assert "and 5 more families" in report


def test_with_a_reference_the_candidates_are_still_listed_when_everything_is_accepted(tmp_path):
    never_raises = _write(tmp_path / "lenient.py", "def parse(t):\n    return t\n") + ":parse"
    strict = _write(tmp_path / "ref.py", "def check(t):\n    if t.endswith('!'):\n        raise ValueError(t)\n") + ":check"
    entries = [{"name": "bang %02d" % i, "op": "insert", "where": "end", "text": "!"} for i in range(1)]
    entries += [{"name": "quiet %02d" % i, "op": "insert", "where": "end", "text": chr(97 + i)} for i in range(25)]
    result = bi.run_bad_inputs(never_raises, ["ok"], entries, timeout=5, reference=strict)
    report = bi.format_report(result)
    assert "accepted nearly every edited input" in report
    assert "bang 00: 1" in report and "candidates, not bugs" in report


# --------------------------------------------------------------------------
# Experimental: one visible option, the others hidden from --help but documented
# --------------------------------------------------------------------------

HIDDEN = ["--bad-inputs-reject", "--bad-inputs-after", "--bad-inputs-reference", "--bad-inputs-catalog",
          "--bad-inputs-timeout"]
ALL_COMPANIONS = ["--bad-inputs-target", "--bad-inputs-seeds"] + HIDDEN


def _help_text(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["qikly", "--help"])
    with pytest.raises(SystemExit):
        cli._parse_args()
    return capsys.readouterr().out


def test_the_default_help_lists_one_experimental_option_and_hides_the_others(monkeypatch, capsys):
    text = _help_text(monkeypatch, capsys)
    assert "--bad-inputs" in text and "EXPERIMENTAL" in text
    # The one visible option's own text may name another option; what must not exist is an entry of its own.
    import re
    for flag in HIDDEN:
        assert not re.search(r"(?m)^\s*%s\b" % re.escape(flag), text), "%s should be hidden from the default --help" % flag
        assert not re.search(r"(?m)^usage:.*%s" % re.escape(flag), text) and ("[%s " % flag) not in text


def test_every_hidden_option_is_documented_in_the_readme_under_experimental():
    readme = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "README.md"),
                  encoding="utf-8").read()
    section = readme[readme.index("\n## Experimental"):]
    section = section[:section.index("\n## ", 5)] if "\n## " in section[5:] else section
    for flag in ALL_COMPANIONS:
        assert flag in section, "%s is hidden from --help, so the README's Experimental section must list it" % flag


def test_the_message_for_a_bare_bad_inputs_lists_every_option(monkeypatch, capsys):
    assert _main(["--bad-inputs"], monkeypatch) == 2
    err = capsys.readouterr().err
    assert "experimental" in err
    for flag in ALL_COMPANIONS:
        assert flag in err
