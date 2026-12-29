"""Run programs with a time limit and stop everything they started."""

import os
import signal
import subprocess
import sys
import threading
import time

# Seconds for one program that reads local files.
TIMEOUT = 10
# Seconds for a stopped program to release its locks before the kill.
GRACE = 2
# Process groups to stop with this process. A program outside its group misses the client's signals.
RUNNING = set()
# Threads that are starting a program RUNNING doesn't list yet.
STARTING = set()
# Signals that asked this process to stop.
REQUESTS = []


def run(args, *, timeout=TIMEOUT, data=None, check=False, grace=GRACE, **options):
    """Return the finished process. On timeout or interruption, stop its children too."""
    STARTING.add(threading.get_ident())
    try:
        with subprocess.Popen(
            args, start_new_session=True, stdin=None if data is None else subprocess.PIPE, **options,
        ) as process:
            RUNNING.add(process.pid)
            try:
                started()
                output, errors = process.communicate(data, timeout=timeout)
            except BaseException:
                stop(process, grace)
                raise
            finally:
                RUNNING.discard(process.pid)
    finally:
        started()
    result = subprocess.CompletedProcess(args, process.returncode, output, errors)
    if check:
        result.check_returncode()
    return result


def output(args, **options):
    """Return the standard output of a program that must succeed."""
    return run(args, check=True, stdout=subprocess.PIPE, **options).stdout


def started():
    """Act on a request to stop that arrived while this thread was starting a program."""
    STARTING.discard(threading.get_ident())
    if REQUESTS:
        sys.exit(128 + REQUESTS[0])


def stop(process, grace):
    deadline = time.monotonic() + grace
    alive = send(process.pid, signal.SIGTERM)
    while alive and time.monotonic() < deadline:
        time.sleep(0.02)
        # A finished leader counts as a member of the group until poll collects it.
        process.poll()
        alive = send(process.pid, 0)
    send(process.pid, signal.SIGKILL)


def send(group, number):
    """Signal the group and return whether it still has members."""
    try:
        os.killpg(group, number)
    except (ProcessLookupError, PermissionError):
        # macOS refuses a signal to a group of finished processes.
        return False
    return True


def stop_with_parent():
    """Pass a request to stop on to the running programs. Call it once from an entry point."""
    for number in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
        # A caller such as nohup can ask to ignore a signal.
        if signal.getsignal(number) != signal.SIG_IGN:
            signal.signal(number, interrupted)


def interrupted(number, _frame):
    REQUESTS.append(number)
    # Programs that other threads wait for need the signal as well.
    for group in tuple(RUNNING):
        send(group, signal.SIGTERM)
    # Leaving now would forget the program that this thread is starting. It leaves in started().
    if threading.get_ident() not in STARTING:
        sys.exit(128 + number)
