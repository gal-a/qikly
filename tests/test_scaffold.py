"""
Tests for project creation and for deriving a task from existing code.

These two commands close the gap between "installed" and "usable". A fresh
install had nowhere to put a task, and the use case the tool exists for,
verifying code somebody else wrote, required hand-writing an interface block
restating signatures already present in the file being pointed at.

The one thing that must never happen here is scaffold writing acceptance
criteria. Criteria derived from an implementation can only describe what that
implementation already does, and a bar that agrees with the code by
construction is exactly the failure the whole tool exists to prevent. It has
its own test.
"""

import pytest
import yaml

from qikly import scaffold


SAMPLE = '''
"""A module someone else wrote."""
from decimal import Decimal


def extract(input_path):
    return []


def transform(rows, tax_rate: Decimal = Decimal("0.2")) -> dict:
    return {"accepted": [], "rejected": []}


def _private_helper():
    return 1


def run_billing(input_paths, output_path) -> None:
    pass
'''


@pytest.fixture
def module(tmp_path):
    p = tmp_path / "src" / "billing.py"
    p.parent.mkdir(parents=True)
    p.write_text(SAMPLE, encoding="utf-8")
    return p


# ------------------------------------------------------- reading the code ----


def test_public_top_level_functions_are_found_in_order(module):
    names = [f.name for f in scaffold.read_functions(module.read_text(encoding="utf-8"))]
    assert names == ["extract", "transform", "run_billing"]


def test_private_helpers_are_not_part_of_the_interface(module):
    names = [f.name for f in scaffold.read_functions(module.read_text(encoding="utf-8"))]
    assert "_private_helper" not in names, "the interface is what tests may call"


def test_signatures_keep_their_annotations(module):
    text, problem = scaffold.build_task(str(module), str(module.parent.parent))
    assert problem is None
    assert "transform(rows, tax_rate: Decimal) -> dict" in text


def test_an_async_function_is_marked_async(tmp_path):
    # The test agent never sees the code. trend-pulse's tools were listed as
    # take_snapshot(...) -> str, so every generated test called a coroutine
    # function without awaiting it and failed on code that was right.
    p = tmp_path / "server.py"
    p.write_text(
        "async def take_snapshot(geo: str) -> str:\n    return geo\n\n"
        "def plain(x):\n    return x\n\n"
        "class Store:\n    async def get(self, key):\n        return key\n",
        encoding="utf-8",
    )
    text, problem = scaffold.build_task(str(p), str(tmp_path))
    assert problem is None
    assert "async take_snapshot(geo: str) -> str" in text
    assert "async plain" not in text and "plain(x)" in text
    assert "async Store.get(key)" in text or "async get(key)" in text


def test_a_context_manager_says_to_use_with(tmp_path):
    # jsonl's open_stream is a @contextlib.contextmanager: calling it runs
    # nothing until `with` enters it, so a test of its TypeError that only
    # called it saw no error, on code that was right.
    p = tmp_path / "streams.py"
    p.write_text(
        "import contextlib\n\n@contextlib.contextmanager\n"
        "def open_stream(source):\n    yield source\n\n"
        "@contextlib.asynccontextmanager\nasync def session():\n    yield 1\n\n"
        "def plain(x):\n    return x\n",
        encoding="utf-8",
    )
    text, problem = scaffold.build_task(str(p), str(tmp_path))
    assert problem is None
    assert "open_stream(source)  (a context manager: use it in a with statement)" in text
    # Entered with `async with`, never awaited, so no `async` prefix.
    assert "session()  (a context manager: use it in an async with statement)" in text
    assert "async session()" not in text
    assert "plain(x)" in text and "plain(x)  (a context" not in text


def test_a_public_alias_of_a_private_class_is_the_interface():
    # msgspec-ext defines class _EmailStr and exports EmailStr = _EmailStr, so
    # --scaffold said "no public top level functions or classes" for a module
    # --score had just raised eleven questions about.
    src = (
        "class _EmailStr(str):\n    def __new__(cls, value: str):\n"
        "        return str.__new__(cls, value)\n"
        "    def domain(self) -> str:\n        return self.split('@')[1]\n\n"
        "def _parse(v):\n    return v\n\n"
        "EmailStr = _EmailStr\nparse = _parse\n_Hidden = _EmailStr\n"
    )
    names = [f.name for f in scaffold.read_interface(src)]
    assert "EmailStr" in names and "EmailStr.domain" in names and "parse" in names
    assert not any(n.startswith("_") for n in names)


def test_the_entrypoint_prefers_a_run_prefixed_function(module):
    fns = scaffold.read_functions(module.read_text(encoding="utf-8"))
    assert scaffold.guess_entrypoint(fns).name == "run_billing"


def test_the_entrypoint_falls_back_to_the_widest_signature():
    src = "def alpha(a):\n    pass\n\ndef beta(a, b, c):\n    pass\n"
    fns = scaffold.read_functions(src)
    assert scaffold.guess_entrypoint(fns).name == "beta"


def test_the_module_path_is_where_a_run_installs_the_code(module):
    """Not relative to the project: tests import the copy the coding agent patches."""
    assert scaffold.module_path(str(module), "BILLING") == "outputs.agent_src.code.BILLING.billing"


# ---------------------------------------------------------- the generated ----


def test_the_generated_task_is_valid_yaml_with_the_interface_filled_in(module):
    text, problem = scaffold.build_task(str(module), str(module.parent.parent))
    assert problem is None
    data = yaml.safe_load(text)
    assert data["task_id"] == "BILLING"
    assert data["interface"]["module"] == "outputs.agent_src.code.BILLING.billing"
    assert len(data["interface"]["integration_functions"]) == 3
    assert data["interface"]["system_entrypoint"].startswith("run_billing")


def test_criteria_are_never_derived_from_the_implementation(module):
    """
    The one thing this command must not do. A criterion read out of the code
    describes what the code already does, so the coding agent would be judged
    against its own behaviour and every run would pass for no reason.
    """
    text, _ = scaffold.build_task(str(module), str(module.parent.parent))
    data = yaml.safe_load(text)
    # startswith, not equality: the placeholder carries an `e.g.` showing the
    # shape of a criterion, and that example is fixed template text. What this
    # test is about is that nothing was read out of the module, so it pins the
    # placeholder rather than the wording of the hint attached to it.
    assert len(data["acceptance_criteria"]) == 1
    assert data["acceptance_criteria"][0].startswith(
        "TODO: one checkable statement, with its boundary value"
    )
    assert len(data["requirements"]) == 1
    assert data["requirements"][0].startswith("TODO: describe what this module must do")
    assert "never sees" in text.lower() or "NEVER sees" in text


def test_the_task_id_can_be_overridden(module):
    text, _ = scaffold.build_task(str(module), str(module.parent.parent), task_id="MY_ID")
    assert yaml.safe_load(text)["task_id"] == "MY_ID"


def test_a_file_with_no_public_functions_is_refused_with_a_reason(tmp_path):
    p = tmp_path / "empty.py"
    p.write_text("X = 1\n\ndef _hidden():\n    pass\n", encoding="utf-8")
    text, problem = scaffold.build_task(str(p), str(tmp_path))
    assert text is None
    assert "no public top level functions" in problem


def test_a_file_that_does_not_parse_is_refused_with_a_reason(tmp_path):
    p = tmp_path / "broken.py"
    p.write_text("def f(:\n    pass\n", encoding="utf-8")
    text, problem = scaffold.build_task(str(p), str(tmp_path))
    assert text is None
    assert "does not parse" in problem


# ------------------------------------------------------------------- init ----


def test_init_creates_a_runnable_layout(tmp_path):
    made, skipped = scaffold.init_project(str(tmp_path))
    assert skipped == []
    for rel in (
        "inputs_private/config/tasks/MY_FIRST_TASK.yaml",
        "inputs_private/data/MY_FIRST_TASK/input_01.csv",
        "inputs_private/config/settings.yaml",
    ):
        assert (tmp_path / rel).exists(), rel


def test_the_starter_task_is_valid_and_carries_both_halves(tmp_path):
    scaffold.init_project(str(tmp_path))
    data = yaml.safe_load(
        (tmp_path / "inputs_private/config/tasks/MY_FIRST_TASK.yaml").read_text(encoding="utf-8")
    )
    assert data["requirements"] and data["acceptance_criteria"]
    assert data["interface"]["module"]


def test_the_starter_criteria_name_boundary_values(tmp_path):
    """
    The starter file is the first thing a new user copies, so its criteria
    have to demonstrate the habit the whole project depends on: a boundary
    stated explicitly, not "must be positive".
    """
    scaffold.init_project(str(tmp_path))
    text = (tmp_path / "inputs_private/config/tasks/MY_FIRST_TASK.yaml").read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    assert any("0 is rejected" in c and "1 is accepted" in c for c in data["acceptance_criteria"])


def test_init_never_overwrites_existing_work(tmp_path):
    scaffold.init_project(str(tmp_path))
    task = tmp_path / "inputs_private/config/tasks/MY_FIRST_TASK.yaml"
    task.write_text("mine\n", encoding="utf-8")
    made, skipped = scaffold.init_project(str(tmp_path))
    assert task.read_text(encoding="utf-8") == "mine\n"
    assert any("MY_FIRST_TASK.yaml" in p for p in skipped)
    assert not any("MY_FIRST_TASK.yaml" in p for p in made)


# ---------------------------------------------------------- the CLI wiring ---


def test_init_writes_where_the_user_is_standing(tmp_path, monkeypatch, capsys):
    """
    cli.py chdirs to the project root at import, so the first version of this
    created its files inside the qikly checkout instead of the user's project.
    The invocation directory has to be captured before that chdir.
    """
    from qikly import cli

    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    assert cli._do_init() == 0
    assert (tmp_path / "inputs_private/config/tasks/MY_FIRST_TASK.yaml").exists()
    assert "Next:" in capsys.readouterr().out


def test_scaffold_writes_the_task_where_the_user_is_standing(tmp_path, monkeypatch, capsys):
    from qikly import cli

    src = tmp_path / "mod.py"
    src.write_text("def run_it(a, b):\n    pass\n", encoding="utf-8")
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    assert cli._do_scaffold("mod.py", None) == 0
    assert (tmp_path / "inputs_private/config/tasks/MOD_VERIFY.yaml").exists()
    assert "acceptance_criteria" in capsys.readouterr().out


def test_scaffold_refuses_to_clobber_an_existing_task(tmp_path, monkeypatch, capsys):
    from qikly import cli

    src = tmp_path / "mod.py"
    src.write_text("def run_it(a):\n    pass\n", encoding="utf-8")
    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    cli._do_scaffold("mod.py", None)
    existing = tmp_path / "inputs_private/config/tasks/MOD_VERIFY.yaml"
    existing.write_text("hand written\n", encoding="utf-8")
    assert cli._do_scaffold("mod.py", None) == 2
    assert existing.read_text(encoding="utf-8") == "hand written\n"


def test_scaffold_reports_a_missing_file_rather_than_raising(tmp_path, monkeypatch, capsys):
    from qikly import cli

    monkeypatch.setattr(cli, "INVOKED_FROM", str(tmp_path))
    assert cli._do_scaffold("nope.py", None) == 2
    assert "no such file" in capsys.readouterr().out


def test_check_criteria_exits_non_zero_when_it_finds_a_contradiction(monkeypatch, capsys):
    """
    A non-zero exit lets a pipeline gate on it, which is the only reason to
    run a check before a run rather than after.
    """
    from qikly import cli
    from qikly.orchestrator.tuning import check_criteria as cc

    monkeypatch.setattr(
        cc, "check", lambda t, seed=None: [{"criterion": "c", "conflicts_with": "r", "why": "w"}]
    )
    assert cli._do_check_criteria("CALC_TAX") == 1
    assert "contradiction" in capsys.readouterr().out


def test_check_criteria_exits_zero_on_a_clean_spec(monkeypatch, capsys):
    from qikly import cli
    from qikly.orchestrator.tuning import check_criteria as cc

    monkeypatch.setattr(cc, "check", lambda t, seed=None: [])
    assert cli._do_check_criteria("CALC_TAX") == 0


# ------------------------------------------- found by running qikly on itself --


def test_no_questions_leaves_the_placeholder():
    text, used = scaffold.with_questions(scaffold.PLACEHOLDER_CRITERIA, [])
    assert (text, used) == (scaffold.PLACEHOLDER_CRITERIA, False)


def test_a_malformed_saved_question_is_skipped_not_a_crash():
    text, used = scaffold.with_questions(
        scaffold.PLACEHOLDER_CRITERIA, [None, {"question": None}, "a string"]
    )
    assert (text, used) == (scaffold.PLACEHOLDER_CRITERIA, False)


def test_a_question_block_that_fails_says_it_was_not_used(monkeypatch):
    from qikly import score_questions

    def broken(*a, **k):
        raise RuntimeError("cannot write the block")

    monkeypatch.setattr(score_questions, "yaml_block", broken)
    text, used = scaffold.with_questions(
        scaffold.PLACEHOLDER_CRITERIA, [{"question": "What should f(0) do?"}]
    )
    assert (text, used) == (scaffold.PLACEHOLDER_CRITERIA, False)


def test_without_the_placeholder_line_nothing_is_replaced():
    text = 'acceptance_criteria:\n  - "a criterion the user wrote"\n'
    assert scaffold.with_questions(text, [{"question": "What should f(0) do?"}]) == (text, False)


def test_scaffold_preserves_positional_and_keyword_only_parameters(module):
    module.write_text(
        "def free(total, /, *, member: bool): pass\n"
        "class Shop:\n    def free(self, amount, /, *, member): pass\n",
        encoding="utf-8",
    )
    text, problem = scaffold.build_task(str(module), str(module.parent.parent))
    assert not problem
    assert "free(total, /, *, member: bool)" in text
    assert "Shop.free(amount, /, *, member)" in text
