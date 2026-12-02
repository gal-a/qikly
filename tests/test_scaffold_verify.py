"""
Step 2 for code you already have: `qikly --scaffold PATH` after `qikly
--score PATH`, then `--validate`, `--tasks` and `--take-tests` on the same
PATH.

What these pin, in order of how much a failure would cost a first-time user:

- the task file leaves only the questions to answer: nothing qikly can read
  from the code is a TODO, and the data file is never only a header;
- each question says what the code does beside the value in question, never
  at it, and none of that reaches either agent;
- a question left as TODO is skipped, not sent as a criterion, and a file
  with nothing answered is stopped before a paid run;
- the path given to --score names the task in every later step, for a file
  and for a folder.
"""
import json
import os
import shutil
import re

import pytest
import yaml

from qikly import cli, score_questions

PRICING = ('def apply_discount(price, rate):\n'
           '    if rate < 0 or rate > 100:\n'
           '        raise ValueError("rate out of range")\n'
           '    return round(price * (1 - rate / 100), 2)\n'
           '\n'
           '\n'
           'def label(code):\n'
           '    if code.strip().lower() == "vip":\n'
           '        return "gold"\n'
           '    return "standard"\n')
TESTS = ('from pricing import apply_discount, label\n'
         '\n'
         '\n'
         'def test_discount():\n'
         '    assert apply_discount(100, 10) == 90.0\n'
         '\n'
         '\n'
         'def test_label():\n'
         '    assert label("vip") == "gold"\n')
TASK = os.path.join("inputs_private", "config", "tasks", "PRICING_VERIFY.yaml")


def _project(root, name="pricing.py"):
    (root / name).write_text(PRICING, encoding="utf-8")
    (root / "tests").mkdir(exist_ok=True)
    stem = os.path.splitext(name)[0]
    (root / "tests" / f"test_{stem}.py").write_text(
        TESTS.replace("from pricing", f"from {stem}"), encoding="utf-8")


# One worker for the whole file, so the scoring below runs once: spread over
# four workers, each ran its own, about 16 seconds each.
pytestmark = pytest.mark.xdist_group("scaffold_verify")


@pytest.fixture(scope="module")
def _scored_once(tmp_path_factory):
    """Step 1 run once for the whole file: about 10 seconds a run, and every
    test below starts from the same scored project. Each test gets its own
    copy, so nothing one test writes reaches another."""
    root = tmp_path_factory.mktemp("scored")
    _project(root)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(cli, "INVOKED_FROM", str(root))
        mp.chdir(root)
        mp.syspath_prepend(str(root))
        assert cli._do_score_suite(None, None, None, code="pricing.py", tests=None) == 0
    return root


@pytest.fixture
def scored(_scored_once, tmp_path, monkeypatch):
    """A project scored the way step 1 scores it, run from its folder."""
    shutil.copytree(_scored_once, tmp_path, dirs_exist_ok=True)
    # Step 1 saves absolute paths: point the copy at its own folder, as a
    # score taken here would have.
    for saved in tmp_path.rglob("*.json"):
        text = saved.read_text(encoding="utf-8")
        saved.write_text(text.replace(json.dumps(str(_scored_once))[1:-1],
                                      json.dumps(str(tmp_path))[1:-1]), encoding="utf-8")
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(tmp_path))
    return tmp_path


def _answer(text, call, answer):
    """`text` with the TODO under "What should <call> do?" replaced by `answer`."""
    at = text.index(f"What should {call} do?")
    todo = re.compile(r'^  - "TODO: [^"]*"$', re.M).search(text, at)
    return text[:todo.start()] + "  - " + answer + text[todo.end():]


def _pick(text, call, words):
    """The number of the option under "What should <call> do?" that says
    `words`. Options are shuffled by the question, never in a fixed order, so
    a test finds the behaviour it wants rather than assuming its position."""
    at = text.index(f"What should {call} do?")
    end = re.compile(r'^  - "TODO: [^"]*"$', re.M).search(text, at).start()
    found = [m.group(1) for m in re.finditer(r"^  #\?   (\d+) = (.*)$", text[at:end], re.M)
             if words in m.group(2)]
    assert len(found) == 1, (call, words, text[at:end])
    return found[0]


def _task(root):
    return (root / TASK).read_text(encoding="utf-8")


def test_only_the_questions_are_left_to_answer(scored):
    assert cli._do_scaffold("pricing.py", None) == 0
    text = _task(scored)
    task = yaml.safe_load(text)
    for field in ("task_name", "description", "interface"):
        assert "TODO" not in str(task[field]), field
    # Marked, so it is read before a run; still never a rule from the code.
    assert task["requirements"][0].startswith("TODO: MODIFY THIS: pricing.py ")
    criteria = task["acceptance_criteria"]
    assert criteria and all(c.startswith("TODO: pick 1, 2, 3 or 4") for c in criteria), criteria
    assert task["seed"]["implementation"] == "pricing.py"
    data = (scored / "inputs_private" / "data" / "PRICING" / "input_01.csv").read_text()
    assert data.splitlines()[0] == "price,rate,code"
    assert len(data.splitlines()) > 1, "the data file is only a header"


def test_each_question_says_what_the_code_does_beside_the_value(scored):
    cli._do_scaffold("pricing.py", None)
    text = _task(scored)
    assert "#? What should apply_discount(100, 100) do?" in text
    assert "raises ValueError   (as rate 101 does now)" in text
    assert "today rate 99 returns 1.0" in text
    # Never at the value itself: that is the question.
    assert "as rate 100 does now" not in text
    raises = _pick(text, "apply_discount(100, 100)", "raises ValueError")
    assert (f"#?   {raises} = apply_discount(100, 100) raises ValueError   "
            f"(as rate 101 does now)") in text
    assert '- "TODO: pick 1, 2, 3 or 4, or write your own"' in text
    # Nothing marks what the code does now, and `keep` is never offered.
    assert "(as your code does now)" not in text
    assert ", keep, or write your own" not in text


def test_no_agent_reads_the_notes(scored):
    from qikly.agent_api.agent_interface import _read_task
    cli._do_scaffold("pricing.py", None)
    sent = _read_task("PRICING_VERIFY")
    assert "#?" not in sent and "replace the answer line below" not in sent
    assert "rate 101" not in sent


def test_a_question_left_as_todo_is_skipped(scored):
    from qikly.agent_api.agent_interface import read_acceptance_criteria
    cli._do_scaffold("pricing.py", None)
    path = scored / TASK
    text = _answer(path.read_text(encoding="utf-8"), 'apply_discount(100, 100)', '"apply_discount(100, 100) raises ValueError"')
    path.write_text(text, encoding="utf-8")
    assert read_acceptance_criteria("PRICING_VERIFY") == [
        "apply_discount(100, 100) raises ValueError"]


def test_validate_stops_a_file_with_nothing_answered(scored):
    from qikly.validate import check_task
    cli._do_scaffold("pricing.py", None)
    errors, warnings = check_task(str(scored / TASK))
    assert any("none of its" in e for e in errors), errors
    path = scored / TASK
    path.write_text(_answer(path.read_text(encoding="utf-8"), "label('VIP')", '"label(\'VIP\') returns \'gold\'"'),
        encoding="utf-8")
    errors, warnings = check_task(str(path))
    assert not errors, errors
    assert any("a run skips" in w for w in warnings), warnings


def test_the_path_names_the_task_in_every_later_step(scored, capsys):
    assert cli._task_ids_for("pricing.py") is None
    assert "qikly --scaffold pricing.py" in capsys.readouterr().err
    cli._do_scaffold("pricing.py", None)
    assert cli._task_ids_for("pricing.py") == "PRICING_VERIFY"
    assert cli._task_ids_for(".") == "PRICING_VERIFY"
    # A task id still works as one, as before.
    assert cli._task_ids_for("PRICING_VERIFY,OTHER") == "PRICING_VERIFY,OTHER"


def test_the_step_after_a_run_names_the_module(scored, capsys, monkeypatch):
    cli._do_scaffold("pricing.py", None)
    from qikly.agent_api import agent_interface
    monkeypatch.setattr(agent_interface, "task_config_path",
                        lambda task_id: str(scored / TASK))
    cli._say_take_tests(["PRICING_VERIFY"])
    assert "Next: qikly --take-tests pricing.py" in capsys.readouterr().out


def test_scaffold_says_the_same_path_for_the_next_steps(scored, capsys):
    capsys.readouterr()
    cli._do_scaffold("pricing.py", None)
    out = capsys.readouterr().out
    assert "qikly --validate pricing.py" in out
    assert "qikly --tasks pricing.py" in out


def test_a_folder_gets_a_task_file_for_each_module_it_was_asked_about(tmp_path, monkeypatch):
    shop = tmp_path / "shop"
    shop.mkdir()
    _project(shop, "pricing.py")
    _project(shop, "prices2.py")
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(shop))
    assert cli._scaffold_folder(str(shop)) == 2, "nothing scored yet"
    assert cli._do_score_suite(None, None, None, code="shop", tests="shop/tests") == 0
    assert cli._do_scaffold("shop", None) == 0
    tasks = tmp_path / "inputs_private" / "config" / "tasks"
    assert sorted(os.listdir(tasks)) == ["PRICES2_VERIFY.yaml", "PRICING_VERIFY.yaml"]
    assert cli._task_ids_for("shop") == "PRICES2_VERIFY,PRICING_VERIFY"


def test_score_points_at_scaffold(tmp_path):
    questions = [{"path": str(tmp_path / "pricing.py"), "question": "q"}]
    (tmp_path / "pricing.py").write_text(PRICING)
    advice = score_questions.advice(questions, str(tmp_path))
    assert advice == ["Next: `qikly --scaffold pricing.py` writes the task file, "
                      "with these questions in it to answer."]


# ------------------------------------------- the Fable audit of bdb698a --

def test_a_boundary_is_never_probed_in_a_function_that_writes_files(tmp_path):
    from qikly import start_options as so
    marker = tmp_path / "marker.txt"
    source = ("def record(n, log=%r):\n"
              "    with open(log, 'a') as handle:\n"
              "        handle.write('called with %%s' %% n)\n"
              "    if n > 10:\n"
              "        raise ValueError(n)\n"
              "    return n\n") % str(marker)
    (tmp_path / "iomod.py").write_text(source, encoding="utf-8")
    question = {"function": "record", "edge": "10", "line": 4,
                "path": str(tmp_path / "iomod.py")}
    tests = ["from iomod import record\n\ndef test_r():\n    assert record(3) == 3\n"]
    assert so.boundary_options(question, source, tests, str(tmp_path)) is None
    assert not marker.exists()


def test_a_package_init_is_named_for_its_package(tmp_path, monkeypatch):
    pkg = tmp_path / "mypkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("def top(x):\n    return x\n", encoding="utf-8")
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    assert cli._do_scaffold(os.path.join("mypkg", "__init__.py"), None) == 0
    tasks = tmp_path / "inputs_private" / "config" / "tasks"
    assert os.listdir(tasks) == ["MYPKG_VERIFY.yaml"]
    assert cli._task_ids_for(os.path.join("mypkg", "__init__.py")) == "MYPKG_VERIFY"


def test_two_modules_of_one_name_never_share_a_task(tmp_path, monkeypatch):
    for folder in ("a", "b"):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "util.py").write_text("def f(x):\n    return x\n",
                                                   encoding="utf-8")
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    assert cli._do_scaffold(os.path.join("a", "util.py"), None) == 0
    assert cli._do_scaffold(os.path.join("b", "util.py"), None) == 0
    tasks = tmp_path / "inputs_private" / "config" / "tasks"
    assert sorted(os.listdir(tasks)) == ["B_UTIL_VERIFY.yaml", "UTIL_VERIFY.yaml"]
    assert cli._task_ids_for(os.path.join("a", "util.py")) == "UTIL_VERIFY"
    assert cli._task_ids_for(os.path.join("b", "util.py")) == "B_UTIL_VERIFY"
    # The same module again is refused, not renamed.
    assert cli._do_scaffold(os.path.join("b", "util.py"), None) == 2


def test_a_task_id_task_is_found_by_its_path_and_named_after_a_run(
        scored, capsys, monkeypatch):
    assert cli._do_scaffold("pricing.py", "SHOP") == 0
    assert cli._task_ids_for("pricing.py") == "SHOP_VERIFY"
    from qikly.agent_api import agent_interface
    tasks = scored / "inputs_private" / "config" / "tasks"
    monkeypatch.setattr(agent_interface, "task_config_path",
                        lambda task_id: str(tasks / f"{task_id}.yaml"))
    cli._do_scaffold("pricing.py", None)
    capsys.readouterr()
    # Two tasks name pricing.py now, so the path would run both: the id.
    cli._say_take_tests(["SHOP_VERIFY"])
    assert "Next: qikly --take-tests SHOP_VERIFY" in capsys.readouterr().out


def test_validate_and_the_run_agree_on_what_a_todo_is(scored):
    from qikly.agent_api.agent_interface import read_acceptance_criteria
    from qikly.validate import check_task
    cli._do_scaffold("pricing.py", None)
    path = scored / TASK
    text = path.read_text(encoding="utf-8")
    text = _answer(text, 'apply_discount(100, 0)', '"TODO apply_discount(100, 0) returns 5"')
    text = _answer(text, "label('VIP')", '"label(\'VIP\') returns \'gold\' (TODO: confirm with sales)"')
    path.write_text(text, encoding="utf-8")
    sent = read_acceptance_criteria("PRICING_VERIFY")
    assert sent == ["label('VIP') returns 'gold' (TODO: confirm with sales)"]
    errors, warnings = check_task(str(path))
    # One question per kind of fault the score planted; the count moves when a kind is added.
    assert not errors and any(re.search(r"1 of its \d+", w) for w in warnings), (errors, warnings)


@pytest.mark.parametrize("text, kept", [
    ('acceptance_criteria: ["TODO: a", "f(1) returns 2"]\n', ["TODO: a", "f(1) returns 2"]),
    ('acceptance_criteria:\n  -\n    "TODO: a"\n  - "f(1) returns 2"\n', ["f(1) returns 2"]),
    ('acceptance_criteria:\n  - "TODO-list f(2) returns 3"\n', ["TODO-list f(2) returns 3"]),
    ('acceptance_criteria:\n  - &x "TODO: a"\n  - "f(1) returns 2"\nother: *x\n',
     ["TODO: a", "f(1) returns 2"]),
    ('acceptance_criteria:\n  - |\n    TODO: a\n  - "f(1) returns 2"\n', ["f(1) returns 2"]),
])
def test_a_todo_goes_whole_and_nothing_else_does(text, kept):
    assert (yaml.safe_load(score_questions.drop_todo_criteria(text))
            ["acceptance_criteria"]) == kept


def test_copied_tests_are_numbered_as_test_generation_saw_the_criteria(
        scored, monkeypatch):
    from qikly import take_tests
    cli._do_scaffold("pricing.py", None)
    path = scored / TASK
    path.write_text(_answer(path.read_text(encoding="utf-8"), "label('VIP')", '"label(\'VIP\') returns \'gold\'"'),
        encoding="utf-8")
    seen = {}
    monkeypatch.setattr(take_tests, "_run",
                        lambda cwd, written, count=0: seen.setdefault("count", count))
    (scored / "outputs" / "tests" / "PRICING_VERIFY" / "integration").mkdir(parents=True)
    (scored / "outputs" / "tests" / "PRICING_VERIFY" / "integration" /
     "test_integration.py").write_text(
        "from outputs.agent_src.code.PRICING_VERIFY.pricing import label\n\n"
        "def test_vip():\n    assert label('VIP') == 'gold'\n", encoding="utf-8")
    take_tests.take(str(scored), "PRICING_VERIFY", str(scored / "tests"), say=lambda *a: None)
    assert seen["count"] == 1


def test_a_run_with_nothing_answered_is_not_started(scored, monkeypatch):
    cli._do_scaffold("pricing.py", None)
    from qikly.agent_api import agent_interface
    monkeypatch.setattr(agent_interface, "task_config_path",
                        lambda task_id: str(scored / TASK))
    assert cli._all_todo(["PRICING_VERIFY"]) == ["PRICING_VERIFY"]


# --------------------------------------- the Fable re-audit of 67b6756 --

def test_a_renamed_task_keeps_the_documents_criteria(tmp_path, monkeypatch):
    for folder in ("a", "b"):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "util.py").write_text("def double(x):\n    return 2 * x\n",
                                                   encoding="utf-8")
    (tmp_path / "feature.md").write_text(
        "## Acceptance criteria\n\n- double(2) returns 4\n- double(0) returns 0\n",
        encoding="utf-8")
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    for folder in ("a", "b"):
        assert cli._do_scaffold(os.path.join(folder, "util.py"), None, "feature.md") == 0
    tasks = tmp_path / "inputs_private" / "config" / "tasks"
    for name in ("UTIL_VERIFY.yaml", "B_UTIL_VERIFY.yaml"):
        criteria = yaml.safe_load((tasks / name).read_text(encoding="utf-8"))[
            "acceptance_criteria"]
        assert "double(2) returns 4" in criteria, (name, criteria)


def test_a_renamed_task_never_starts_with_a_digit(tmp_path, monkeypatch):
    for folder in ("a", "2024"):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "util.py").write_text("def f(x):\n    return x\n",
                                                   encoding="utf-8")
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    cli._do_scaffold(os.path.join("a", "util.py"), None)
    assert cli._do_scaffold(os.path.join("2024", "util.py"), None) == 0
    tasks = tmp_path / "inputs_private" / "config" / "tasks"
    assert "DIR_2024_UTIL_VERIFY.yaml" in os.listdir(tasks)


def test_validate_numbers_criteria_as_test_generation_does(scored):
    from qikly import fixture_reach
    from qikly.validate import check_task
    cli._do_scaffold("pricing.py", None)
    seen = {}
    real = fixture_reach.describe
    path = scored / TASK
    path.write_text(_answer(path.read_text(encoding="utf-8"), 'apply_discount(100, 100)', '"apply_discount(100, 100) raises ValueError"'), encoding="utf-8")

    def spy(task, name, read):
        seen["criteria"] = task.get("acceptance_criteria")
        return real(task, name, read)
    import qikly.fixture_reach
    qikly.fixture_reach.describe = spy
    try:
        check_task(str(path))
    finally:
        qikly.fixture_reach.describe = real
    assert seen["criteria"] == ["apply_discount(100, 100) raises ValueError"]


# ------------------------------------------ the Fable audit of 0cdd358 --

def test_the_requirements_mark_never_reaches_an_agent(scored):
    """
    Left in place, "TODO: MODIFY THIS:" read as an order to the coding agent
    to modify the code; the line goes to the agents without it, so it still
    says to keep what the code does.
    """
    from qikly.agent_api.agent_interface import _read_task
    cli._do_scaffold("pricing.py", None)
    assert "TODO: MODIFY THIS:" in (scored / TASK).read_text(encoding="utf-8")
    sent = _read_task("PRICING_VERIFY")
    assert "MODIFY THIS" not in sent
    assert '- "pricing.py does what its code does now; keep that' in sent


# ----------------------------------------------- answering with a number --

def test_a_number_and_a_value_become_criteria_with_or_without_quotes(scored):
    from qikly.agent_api.agent_interface import read_acceptance_criteria
    cli._do_scaffold("pricing.py", None)
    path = scored / TASK
    text = path.read_text(encoding="utf-8")
    value = _pick(text, "apply_discount(100, 0)", "returns VALUE")
    for call, answer in (
            ("apply_discount(100, 0)", f"{value}: 100.0"),
            ("apply_discount(100, -11)", _pick(text, "apply_discount(100, -11)", "raises")),
            ("apply_discount(100, 100)",
             '"%s"' % _pick(text, "apply_discount(100, 100)", "raises")),
            ("apply_discount(100, 10.333)",
             "'%s'" % _pick(text, "apply_discount(100, 10.333)", "returns 89.67")),
            ("label(' vip ')", _pick(text, "label(' vip ')", "'gold'")),
            ("label('VIP')", "label('VIP') returns 'gold' always")):
        text = _answer(text, call, answer)
    path.write_text(text, encoding="utf-8")
    # The order follows the questions in the file, which moves when a kind of fault is added,
    # so what is asserted is that each answer became its criterion.
    assert sorted(read_acceptance_criteria("PRICING_VERIFY")) == sorted([
        "apply_discount(100, 0) returns 100.0",
        "apply_discount(100, -11) raises ValueError",
        "apply_discount(100, 100) raises ValueError",
        "apply_discount(100, 10.333) returns 89.67",
        "label(' vip ') returns 'gold'",
        "label('VIP') returns 'gold' always",
    ])
    # The file keeps what was typed.
    assert f"  - {value}: 100.0\n" in path.read_text(encoding="utf-8")


def test_keep_in_a_new_file_names_the_numbers_to_pick(scored):
    """A new file marks no option as what the code does now, so `keep` has
    nothing to pick: it is a problem that says which numbers to choose from,
    never a silent pick of the code's own behaviour."""
    from qikly.validate import check_task
    cli._do_scaffold("pricing.py", None)
    path = scored / TASK
    path.write_text(_answer(path.read_text(encoding="utf-8"),
                            "label(' vip ')", "keep"), encoding="utf-8")
    errors, _ = check_task(str(path))
    assert any("answers 'keep'" in e and "pick 1 or 2 or 3 or 4" in e for e in errors), errors


def test_keep_still_expands_in_a_file_written_by_0_6_4():
    """0.6.4 marked one option "(as your code does now)" and offered `keep`
    for it. A file it wrote, already answered with `keep`, still works."""
    text = ("acceptance_criteria:\n"
            "  #? What should label(' vip ') do?\n"
            "  #?   1 = label(' vip ') returns 'gold'   (as your code does now)\n"
            "  #?   2 = label(' vip ') returns 'standard'\n"
            "  - keep\n")
    _, expanded, problems = score_questions.expand_answers(text)
    assert problems == []
    assert expanded == [("keep", "label(' vip ') returns 'gold'")]


def test_validate_shows_each_short_answer_and_stops_on_one_it_cannot_read(
        scored, capsys):
    from qikly.validate import check_task
    cli._do_scaffold("pricing.py", None)
    path = scored / TASK
    text = path.read_text(encoding="utf-8")
    raises = _pick(text, "apply_discount(100, 100)", "raises")
    text = _answer(text, "apply_discount(100, 100)", raises)
    text = _answer(text, "apply_discount(100, 0)", "5")
    text = _answer(text, "label('VIP')", "%s: gold" % _pick(text, "label('VIP')", "'gold'"))
    text = _answer(text, "label(' vip ')", "1")
    path.write_text(text, encoding="utf-8")
    errors, _ = check_task(str(path))
    assert any("answers '5'" in e for e in errors), errors
    assert any("takes no value" in e for e in errors), errors
    capsys.readouterr()
    cli._say_expanded(["PRICING_VERIFY"])
    out = capsys.readouterr().out
    assert f"{raises}      ->  apply_discount(100, 100) raises ValueError" in out


def test_keep_is_refused_where_no_option_is_what_the_code_does_now(scored):
    from qikly.validate import check_task
    cli._do_scaffold("pricing.py", None)
    path = scored / TASK
    # At a boundary qikly never runs the value itself, so there is no "now".
    path.write_text(_answer(path.read_text(encoding="utf-8"),
                            "apply_discount(100, 100)", "keep"), encoding="utf-8")
    errors, _ = check_task(str(path))
    assert any("answers 'keep'" in e for e in errors), errors


def test_a_short_answer_never_reaches_the_coding_agent(scored):
    from qikly.agent_api.agent_interface import without_acceptance_criteria
    cli._do_scaffold("pricing.py", None)
    path = scored / TASK
    path.write_text(_answer(path.read_text(encoding="utf-8"),
                            "apply_discount(100, 100)", "2"), encoding="utf-8")
    from qikly.agent_api.agent_interface import _read_task
    handed_over = without_acceptance_criteria(_read_task("PRICING_VERIFY"))
    assert "raises ValueError" not in handed_over


def test_a_bare_number_where_there_are_no_options_is_said_not_crashed_on(tmp_path):
    """
    Found by a first user: `- 1` under the MAX_RATE question, which has no
    numbered options, reached --validate as the integer 1 and crashed it.
    """
    from qikly.validate import check_task
    path = tmp_path / "T_VERIFY.yaml"
    path.write_text(
        'task_id: "T_VERIFY"\nrequirements:\n  - "labels codes"\n'
        'interface:\n  module: "m"\n'
        'acceptance_criteria:\n'
        '  #? rules.py, line 1:\n'
        '  #?     MAX_RATE = 100\n'
        '  #? What should it be?\n'
        '  - 1\n'
        '  - 7\n', encoding="utf-8")
    errors, _ = check_task(str(path))
    assert any("criterion 1 answers '1'" in e and "no numbered options" in e
               for e in errors), errors
    # Not under a question qikly wrote: still no crash, and said.
    assert any("criterion 2 is 7, not a sentence" in e for e in errors), errors


def test_running_the_code_beside_questions_stops_at_its_time_limit(scored, monkeypatch):
    """
    tabulate's ten questions took fifteen minutes with nothing on screen. With
    no time left, every question is written without options, and said.
    """
    from qikly import score_questions, start
    found, _ = score_questions.latest_for(str(scored / "pricing.py"),
                                          str(scored / "qikly-suite-score"))
    out = start.hinted(found, str(scored / "pricing.py"), str(scored), budget=0)
    assert out and all(q.get("unhinted") and not q.get("hint_prompt") for q in out)


def test_validate_counts_doesnt_matter_as_decided_not_as_a_todo(scored):
    from qikly.validate import check_task
    cli._do_scaffold("pricing.py", None)
    path = scored / TASK
    text = path.read_text(encoding="utf-8")
    calls = re.findall(r"What should (.+?) do\?", text)
    # One behaviour picked, every other question "doesn't matter".
    text = _answer(text, calls[0], _pick(text, calls[0], "raises"))
    for call in calls[1:]:
        text = _answer(text, call, "doesn't matter")
    path.write_text(text, encoding="utf-8")
    errors, warnings = check_task(str(path))
    assert errors == [], errors
    said = " ".join(str(w) for w in warnings)
    assert f"{len(calls) - 1} questions answered \"doesn't matter\"" in said, said
    assert "still left as TODO" not in said


def test_validate_stops_a_file_where_everything_doesnt_matter(scored):
    from qikly.validate import check_task
    cli._do_scaffold("pricing.py", None)
    path = scored / TASK
    text = path.read_text(encoding="utf-8")
    for call in re.findall(r"What should (.+?) do\?", text):
        text = _answer(text, call, "either")
    path.write_text(text, encoding="utf-8")
    errors, _ = check_task(str(path))
    assert any("every question is answered \"doesn't matter\"" in e for e in errors), errors
