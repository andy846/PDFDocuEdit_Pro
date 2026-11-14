"""Native Windows ownership/limits, using only disposable child processes."""
import os
import subprocess
import sys

import pytest

from afp.resources import WindowsJob, private_bytes

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows Job Object acceptance")


def test_owned_job_close_terminates_only_its_child():
    owned = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    unrelated = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    job = None
    try:
        job = WindowsJob(owned.pid)
        assert private_bytes(owned.pid) > 0
        job.close()
        owned.wait(timeout=5)
        assert unrelated.poll() is None
    finally:
        if job:
            job.close()
        for child in (owned, unrelated):
            if child.poll() is None:
                child.kill()
            child.wait(timeout=5)


def test_memory_limit_rejects_large_allocation():
    script = "import sys; sys.stdin.readline();\ntry: data = bytearray(128 * 1024**2)\nexcept MemoryError: sys.exit(42)"
    child = subprocess.Popen([sys.executable, "-c", script], stdin=subprocess.PIPE)
    job = None
    try:
        job = WindowsJob(child.pid, limit=64 * 1024**2)
        child.stdin.write(b"go\n")
        child.stdin.flush()
        assert child.wait(timeout=5) == 42
    finally:
        if job:
            job.close()
        if child.poll() is None:
            child.kill()
        child.wait(timeout=5)
        child.stdin.close()
