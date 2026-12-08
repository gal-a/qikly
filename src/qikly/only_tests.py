# -*- coding: utf-8 -*-
"""
Run a test folder while skipping the test files that do not import the code.

pytest is still given the folder, so the project's own collection settings
(collect_ignore, norecursedirs, python_files) apply as they always did, and
the command line does not grow with the number of files. The skipping is done
by a small plugin written to a temporary folder: it is not imported from
qikly, which would load qikly before a suite that is testing qikly itself.
"""

import atexit
import os
import shutil
import tempfile

PLUGIN = "_qikly_only"

_SOURCE = """
SKIP = {skip!r}


def pytest_ignore_collect(collection_path):
    # None, not False: the project's own settings still get their say.
    return True if collection_path.as_posix().endswith(SKIP) else None
"""

_written: dict = {}


def pytest_options(env, skip):
    """
    The environment and extra pytest arguments that leave out the test files in
    `skip`, given relative to the project root. Unchanged when `skip` is empty.
    Only files known not to import the code are listed, so anything else the
    project's settings collect still runs.
    """
    if not skip:
        return env, []
    key = tuple(sorted("/" + p.replace(os.sep, "/") for p in skip))
    if key not in _written:
        folder = tempfile.mkdtemp(prefix="qikly-only-")
        atexit.register(shutil.rmtree, folder, ignore_errors=True)
        with open(os.path.join(folder, PLUGIN + ".py"), "w", encoding="utf-8") as handle:
            handle.write(_SOURCE.format(skip=key))
        _written[key] = folder
    env = dict(os.environ if env is None else env)
    # No trailing separator: an empty PYTHONPATH entry means the current folder.
    env["PYTHONPATH"] = os.pathsep.join(p for p in (_written[key], env.get("PYTHONPATH")) if p)
    return env, ["-p", PLUGIN]
