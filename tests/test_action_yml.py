"""
The GitHub Action, checked against the code it drives.

An action file is the one thing in this repository that nothing executes
locally. Its paths, its environment variable names and its flags are all
strings, and every one of them can rot without a single test failing, until
someone's workflow uploads an empty artifact and they conclude the tool does
not work.

That already nearly happened here: the first version uploaded
`outputs/generated_tests/` and `outputs/generated_code/`, neither of which
exists. The real directories are `outputs/tests/` and `outputs/agent_src/`.
Nothing would have caught it.
"""

import os

import pytest
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(scope="module")
def action():
    with open(os.path.join(ROOT, "action.yml"), encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def _run_step(action):
    return next(s for s in action["runs"]["steps"] if s.get("id") == "run")


def test_it_is_a_composite_action_with_the_documented_outputs(action):
    assert action["runs"]["using"] == "composite"
    assert set(action["outputs"]) == {"junit-xml", "converged"}


def test_every_directory_it_uploads_is_one_the_code_writes(action):
    """
    The check that would have caught the original mistake. Each path is
    compared against the constant the code actually uses, not against a second
    copy of the same guess.
    """
    from qikly.agent_tools import junit
    from qikly.orchestrator import orchestrator

    upload = next(
        s
        for s in action["runs"]["steps"]
        if s.get("uses", "").startswith("actions/upload-artifact")
    )
    paths = [p.strip().rstrip("/") for p in upload["with"]["path"].split("\n") if p.strip()]

    assert orchestrator.GENERATED_TESTS_ROOT in paths, (
        f"the generated suite lives in {orchestrator.GENERATED_TESTS_ROOT}, "
        f"which the action does not upload: {paths}"
    )
    # The JUnit directory has to be inside something uploaded, or the one
    # artifact another system can read never leaves the runner.
    assert any(junit.JUNIT_DIR.startswith(p + "/") or junit.JUNIT_DIR == p for p in paths), (
        f"{junit.JUNIT_DIR} is not covered by any uploaded path: {paths}"
    )


def test_the_junit_glob_excludes_the_per_stage_files(action):
    """
    Both the merged document and the per-stage files sit in one directory, and
    the merged one is the run-level answer. Handing an importer a single stage
    would report part of a run as the whole of it.
    """
    from qikly.orchestrator.orchestrator import resolve_stage_order

    script = _run_step(action)["run"]
    for stage in resolve_stage_order({}):
        assert stage in script, (
            f"stage {stage!r} is not excluded by the action's JUnit glob, so a "
            f"per-stage file could be reported as the run's result"
        )


def test_the_version_check_is_disabled_by_the_real_variable_name(action):
    """A typo here is silent: the check simply runs, on every job, forever."""
    from qikly.version_check import NO_CHECK_ENV

    assert NO_CHECK_ENV in _run_step(action)["env"]


def test_the_provider_variables_match_what_the_code_reads(action):
    env = _run_step(action)["env"]
    for name in ("LLM_PROVIDER", "LLM_MODEL"):
        assert name in env, f"{name} is not passed through"


def test_the_key_reaches_every_provider_and_not_just_one(action):
    """
    The action takes one `api-key` input and one `provider` input, so whichever
    variable it exports the key into has to be a name that every provider
    accepts. It exported GEMINI_API_KEY until 2026-09-07, which the router
    accepts only when the provider is gemini: the openai and anthropic examples
    in docs/PROVIDER_KEY_SETUP.md therefore could not authenticate at all, and
    the failure arrived as "API_KEY environment variable is not set" on a job
    where the user had plainly supplied a key.

    Asserted against the router rather than against a literal, so adding a
    fourth provider whose key variable list is narrower fails here rather than
    in somebody's pipeline.
    """
    from qikly.agent_api.providers.router import _PROVIDERS, accepted_key_vars

    env = _run_step(action)["env"]
    supplied = {name for name in env if name.endswith("API_KEY")}
    assert supplied, "the action passes no API key through at all"

    for provider in _PROVIDERS:
        accepted = set(accepted_key_vars(provider))
        assert supplied & accepted, (
            f"the action exports {sorted(supplied)}, none of which "
            f"{provider} accepts ({sorted(accepted)}), so a run with "
            f"provider: {provider} cannot authenticate"
        )


def test_a_stall_does_not_fail_the_build_by_default(action):
    """
    A run that does not converge is an expected outcome rather than a broken
    pipeline. A tool whose first impression is a red X on someone's main branch
    does not get a second look, so enforcement is opt-in.
    """
    assert action["inputs"]["fail-on-stall"]["default"] == "false"
    assert "fail-on-stall" in _run_step(action)["run"]


def test_the_api_key_is_required_and_never_defaulted(action):
    key = action["inputs"]["api-key"]
    assert key["required"] is True
    assert "default" not in key, "an API key must never have a default"


def test_the_exit_code_survives_the_pipe_to_tee(action):
    """
    `qikly | tee log` reports tee's status, not qikly's, so without this the
    action would call every run converged. The console log is worth having, so
    the fix is to read PIPESTATUS rather than to drop the pipe.
    """
    script = _run_step(action)["run"]
    assert "PIPESTATUS" in script or "pipefail" in script


def test_every_documented_repo_url_points_at_the_real_one():
    """
    Six places named `qikly/qikly`, an owner that does not exist. Four were
    prose links; two were `uses:` lines in workflow templates, where a wrong
    owner does not fail loudly, it fails on a stranger's first CI run with
    "unable to resolve action".

    A seventh survived in `.pre-commit-hooks.yaml`, which this test did not
    read, so the file list now covers every place that names the repo: the
    hook template a stranger copies, and `pyproject.toml`, whose Homepage is
    what PyPI renders.

    The owner is read from the code rather than repeated here, per MAINTAIN's
    rule: anything referenced by string gets a test resolving it against the
    real thing, never against a second copy of the same guess.
    """
    import glob
    import re

    from qikly.version_check import GITHUB_REPO

    owner = GITHUB_REPO.split("/")[0]
    bad = {}
    for path in (
        ["README.md", "action.yml", "pyproject.toml", ".pre-commit-hooks.yaml"]
        + glob.glob("docs/*.md")
        + ["docs/index.html"]
        + glob.glob(".github/workflows/*.yml")
    ):
        with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
            text = handle.read()
        # Two different questions. A github.com link in prose should be this
        # project's. A `uses:` line may legitimately name somebody else's
        # action, so only one naming a repo called qikly under the wrong owner
        # is a mistake.
        #
        # GitHub's own paths are not owner/repo pairs and must not be read as
        # one: github.com/marketplace/actions/... is the Marketplace listing,
        # not a user called "marketplace". Without this the guard rejects the
        # project's own listing, which is how it was found.
        reserved = {
            "marketplace",
            "features",
            "sponsors",
            "orgs",
            "topics",
            "settings",
            "apps",
            "collections",
            "about",
            "pricing",
            "security",
            "enterprise",
            "login",
            "join",
            "site",
        }
        # A dependency downloaded by a workflow is the one honest reason to
        # name somebody else's repository. The registry publishes
        # mcp-publisher as a release binary rather than a package, so the
        # release workflow fetches it from there by URL. Listed here rather
        # than excluded by pattern, so adding a second one is a decision
        # somebody makes on purpose.
        #
        # The README's results line is the other: it links the issues and pull
        # requests filed upstream for problems qikly found in other libraries,
        # so a reader can check each one; the landing page's "Found in real
        # code" list links the same reports. Named one by one for the same
        # reason: each new finding is added here on purpose.
        allowed = {
            "modelcontextprotocol/registry",
            "BrianPugh/cyclopts",
            "Goldziher/prompt-template",
            "basnijholt/markdown-code-runner",
            "martinblech/xmltodict",
            "onlyreadai/onlyread",
            "AlexFlipnote/discord.http",
            "Vedantgitbot/booth",
            "ronikobrosly/RetroFlow",
            "AhsanSheraz/pywho",
            "Yhonatangayer/shroom",
            "markusand/utoml",
            "podhmo/python-node-semver",
            "kedder/ofxstatement-iso20022",
            "iw4p/partialjson",
            "dajiaji/python-cwt",
            "idlesign/vininfo",
            "5j9/wikitextparser",
            "OnroerendErfgoed/brdr",
            "sn/ydnatl",
            "ICRAR/ijson",
            "mdomke/schwifty",
            "erikmunkby/yamlium",
            "dgunning/edgartools",
            "rbarrois/python-semanticversion",
            "apache/airflow",
            "MayersScott/rkn-block-checker",
            "Resk-Security/Resk-LLM",
        }
        wrong = sorted(
            {
                m
                for m in re.findall(r"github\.com/([\w.-]+/[\w.-]+)", text)
                if not m.startswith(owner + "/")
                and m.split("/")[0] not in reserved
                and m not in allowed
            }
            | {
                m
                for m in re.findall(r"uses:\s*([\w.-]+/[\w.-]+)", text)
                if m.split("/")[-1] == "qikly" and not m.startswith(owner + "/")
            }
        )
        if wrong:
            bad[path] = wrong
    assert not bad, f"documents naming a repo that is not {owner}'s: {bad}"


def test_pyproject_and_the_version_check_agree_on_the_repo():
    """
    The update notice reads GitHub for a release title, and pyproject tells
    PyPI where the project lives. Two names for one repository is how a link
    on a package page goes to a 404.
    """
    from qikly.version_check import GITHUB_REPO

    with open(os.path.join(ROOT, "pyproject.toml"), encoding="utf-8") as handle:
        text = handle.read()
    assert f"github.com/{GITHUB_REPO}" in text


def test_every_pinned_use_of_our_own_action_is_the_current_version():
    """
    Four files tell a user to write `uses: gal-a/qikly@vX`, and nothing kept
    them current. They all still said v0.3.0 at 0.3.4, so the template someone
    copies pinned an action four releases old and nothing failed.

    Pinning an exact version is deliberate: an action that moves under a user
    without warning is worse than one that is behind. But then the pin has to
    be maintained, and a pin nobody maintains is just rot with a version number
    on it.
    """
    import pathlib
    import re

    import qikly

    root = pathlib.Path(qikly.__file__).resolve().parents[2]
    declared = re.search(
        r'^version\s*=\s*"([^"]+)"', (root / "pyproject.toml").read_text(encoding="utf-8"), re.M
    ).group(1)
    # Two forms are correct: the exact current version, and the moving
    # major alias that release.yml repoints on every publish. Anything
    # else is a pin that has gone stale.
    expected = {f"gal-a/qikly@v{declared}", f"gal-a/qikly@v{declared.split(chr(46))[0]}"}

    stale = {}
    for path in (
        list(root.glob("*.md"))
        + list(root.glob("docs/*.md"))
        + list(root.glob(".github/workflows/*.yml"))
    ):
        if path.name == "CHANGELOG.md":
            continue  # a changelog records what past versions said, on purpose
        text = path.read_text(encoding="utf-8")
        # Prose also names this action's pin bare, as in "`@v0.3.4` is an exact
        # pin", and that form went stale unnoticed for three releases. A tag
        # after a name or a slash belongs to some other action, so it is left out.
        bare = [
            "gal-a/qikly" + m for m in re.findall(r"(?<![\w/.-])@v[0-9]+\.[0-9]+\.[0-9]+", text)
        ]
        for found in re.findall(r"gal-a/qikly@v[0-9][^\s`'\"]*", text) + bare:
            if found not in expected:
                stale.setdefault(path.name, set()).add(found)

    assert not stale, (
        f"these pin an old version of the action, expected one of {sorted(expected)}: "
        + ", ".join(f"{k} ({', '.join(sorted(v))})" for k, v in sorted(stale.items()))
    )


def test_every_version_pin_a_reader_would_copy_is_the_current_one():
    """
    The `uses:` pins were guarded and the `qikly==` pins were not, so the two
    example workflows went on installing 0.3.0 for many releases. People copy
    these files, and an old pin installs an old tool without saying so.
    """
    import glob
    import re

    with open(os.path.join(ROOT, "pyproject.toml"), encoding="utf-8") as handle:
        current = re.search(r'^version = "([^"]+)"', handle.read(), re.M).group(1)
    paths = (
        ["README.md", "action.yml"]
        + glob.glob(os.path.join(ROOT, "docs", "*.md"))
        + glob.glob(os.path.join(ROOT, ".github", "workflows", "qikly-*.yml"))
        + glob.glob(os.path.join(ROOT, "docs", "examples", "*.yml"))
    )
    found, stale = 0, {}
    for path in paths:
        with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
            pins = re.findall(r"qikly(?:\[[a-z]+\])?==(\d+\.\d+\.\d+)", handle.read())
        found += len(pins)
        old = sorted(set(pins) - {current})
        if old:
            stale[os.path.relpath(os.path.join(ROOT, path), ROOT)] = old
    assert found, "no qikly== pin found: this guard is no longer looking anywhere"
    assert not stale, "pins that are not %s: %s" % (current, stale)
