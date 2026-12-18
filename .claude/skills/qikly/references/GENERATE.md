# Draft tests for one Python module

## In a coding agent

1. Find the agreed behavior and the actual module. Use local checks first.
   For an existing task run `qikly --validate --tasks shipping.py`. If there
   is a relevant passing suite, use `qikly --score shipping.py --with-tests
   tests --json` to locate gaps. If a task needs scaffolding, use
   `QIKLY_NO_DRAFT=1 qikly --scaffold shipping.py`. Scaffolding can run the
   module for hints from an earlier score, so use an approved environment.
2. Use settled requirements to decide expected values. Use the module for
   signatures and imports. If the requested tests still need work, draft
   them through the current harness. A separate provider API key is only
   needed for Qikly's direct model commands. Continue within the existing
   assignment. Ask the caller only for missing behavior or permission.
3. If a fresh context is needed and delegation is available, give a test
   author the target module, its signatures, settled requirements, relevant
   fixtures and any missed changes. Have that agent draft pytest cases and
   use Qikly's local checks for evidence. Keep the module and original tests
   intact. Have the agent return candidate paths, the requirement each test
   covers and any unresolved choices. Run one author for the scoped work.
4. Review imports, expected values, side effects and skips before executing
   drafts. Adopt approved tests under new names. Verify that pytest imports
   the intended checkout and that the tests collect and pass as expected.
   Return wrong expectations to the test author and verified defects to the
   caller. Recheck the same case after a fix. If scoring was requested, use
   `SCORE.md` once the suite passes.

Score-only requests end with the score and its limits. Use the known
requirements to judge equivalent changes and return ambiguous rules.

## Direct generation from a script or terminal

Use `qikly --propose-unit-tests --tasks shipping.py` when the caller selects
Qikly's own generator. Check that the flag appears in `qikly --help`.
Select one task whose seed is an importable Python file with public
functions or classes. Package directory seeds and `__init__.py` are
unsupported.

Refresh stale task details from a separate scaffold. Put callable signatures
in `interface`, product decisions in `requirements`, and concrete
consequences in `acceptance_criteria`. Keep the scaffold's `interface.module`
for import rewriting. Validate the task before generation.

Authorize Qikly's provider API key, the source, task and test prompt overrides
sent to the provider, and the cost. Set `LLM_PROVIDER` and `LLM_MODEL` if
needed to select the approved provider and model. The command previews the
files and batches. It allows up to three draft attempts per batch plus
transport and SDK retries. Fixture data rows stay local.

Review each `.py.txt` before adoption and run project pytest against the
real checkout. The draft folder stays after generation starts. Reconcile
any interrupted call and move the folder aside before retrying. Target only
outstanding criteria when possible and preserve user edits.
