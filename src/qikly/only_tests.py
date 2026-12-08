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
ONLY = {only!r}


def pytest_ignore_collect(collection_path):
    path = collection_path
    if path.suffix != ".py" or path.name in ("__init__.py", "conftest.py"):
        return None
    if not path.is_file() or path.as_posix().endswith(ONLY):
        return None
    return True
"""

_written: dict = {}


def pytest_options(env, only):
    """
    The environment and extra pytest arguments that run only the files in
    `only`, given relative to the project root. Unchanged when `only` is empty.
    """
    if not only:
        return env, []
    key = tuple(sorted("/" + p.replace(os.sep, "/") for p in only))
    if key not in _written:
        folder = tempfile.mkdtemp(prefix="qikly-only-")
        atexit.register(shutil.rmtree, folder, ignore_errors=True)
        with open(os.path.join(folder, PLUGIN + ".py"), "w", encoding="utf-8") as handle:
            handle.write(_SOURCE.format(only=key))
        _written[key] = folder
    env = dict(os.environ if env is None else env)
    # No trailing separator: an empty PYTHONPATH entry means the current folder.
    env["PYTHONPATH"] = os.pathsep.join(p for p in (_written[key], env.get("PYTHONPATH")) if p)
    return env, ["-p", PLUGIN]
