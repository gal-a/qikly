"""A process the target leaves behind must not cost a finished run its results."""

import textwrap

from qikly import bad_inputs as bi

# The target starts a helper that outlives the worker. It inherits the worker's
# working folder, which on Windows keeps that folder from being deleted, and the
# worker has exited by the time the process tree is killed, so the helper is not
# part of the tree any more.
TARGET = textwrap.dedent(
    """
    import subprocess
    import sys

    def parse(text):
        subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(8)"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return text
    """
)


def test_a_helper_process_left_running_does_not_lose_the_results(tmp_path):
    path = tmp_path / "leaves_a_helper.py"
    path.write_text(TARGET, encoding="utf-8")
    statuses, aborted = bi.run_pass(
        {"target": str(path) + ":parse", "sys_path": str(tmp_path)}, ["ok"], timeout=30
    )
    assert statuses == ["accepted"]
    assert aborted is False
