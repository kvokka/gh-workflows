"""Watch the programs that a test starts."""

import os
import time
from pathlib import Path


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # Without a reaper in a container, a dead orphan stays as a zombie.
    status = Path(f"/proc/{pid}/stat")
    try:
        return not status.exists() or status.read_text().rpartition(")")[2].split()[0] != "Z"
    except (FileNotFoundError, ProcessLookupError):
        return False


def assert_stopped(test, pids):
    # The system collects an orphan soon after its death.
    deadline = time.monotonic() + 5
    while running := [pid for pid in pids if alive(pid)]:
        test.assertLess(time.monotonic(), deadline, f"Still running: {running}")
        time.sleep(0.02)
