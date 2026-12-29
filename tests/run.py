"""Run the suite in a random order with repository and per-test deadlines."""

import argparse
import multiprocessing
import os
import random
import shlex
import signal
import sys
import time
import unittest
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from io import StringIO
from itertools import batched
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Seconds for the whole run and for one test. The project checks action sets both variables.
BUDGETS = {"CI_BUDGET_SECONDS": 300, "TEST_BUDGET_SECONDS": 20}
# A smaller batch leaves less work for the last worker but repeats the class fixtures more often.
BATCH = 4


def classes(suite):
    items = list(suite)
    if any(isinstance(item, unittest.TestSuite) for item in items):
        for item in items:
            yield from classes(item)
    else:
        yield items


def batches(suite, seed):
    """Cut each class into batches so that a long module can't hold up the end of the run."""
    order = random.Random(seed)
    groups = []
    for tests in classes(suite):
        order.shuffle(tests)
        groups.extend(map(unittest.TestSuite, batched(tests, BATCH, strict=False)))
    order.shuffle(groups)
    return groups


def run_group(suite, *, deadline, per_test):
    """Keep class fixtures and timers local to a process."""
    def expire(_number, _frame):
        if time.monotonic() >= deadline:
            sys.exit("Project check time budget exceeded")
        raise TimeoutError("Test time budget exceeded")

    def arm(seconds=None):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            sys.exit("Project check time budget exceeded")
        signal.setitimer(signal.ITIMER_REAL, min(seconds, remaining) if seconds else remaining)

    class Result(unittest.TextTestResult):
        def startTest(self, test):
            super().startTest(test)
            arm(per_test)

        def stopTest(self, test):
            arm()
            super().stopTest(test)

    signal.signal(signal.SIGALRM, expire)
    arm()
    output = StringIO()
    try:
        result = unittest.TextTestRunner(stream=output, resultclass=Result).run(suite)
        passed = result.wasSuccessful()
        report = output.getvalue() if not passed or result.skipped else ""
        return result.testsRun, passed, report
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)


def run(directory, seed=None):
    if seed is None:
        seed = random.SystemRandom().randrange(2**32)
    print(f"Random seed {seed}. To repeat this order, run: mise -C {shlex.quote(str(ROOT))} run test --seed {seed}",
          file=sys.stderr, flush=True)
    budgets = {name: int(os.environ.get(name, default)) for name, default in BUDGETS.items()}
    start = time.monotonic()
    deadline = start + budgets["CI_BUDGET_SECONDS"]

    def expire(_number, _frame):
        sys.exit("Project check time budget exceeded")

    signal.signal(signal.SIGALRM, expire)
    signal.setitimer(signal.ITIMER_REAL, budgets["CI_BUDGET_SECONDS"])
    try:
        groups = batches(unittest.defaultTestLoader.discover(str(directory)), seed)
        execute = partial(run_group, deadline=deadline, per_test=budgets["TEST_BUDGET_SECONDS"])
        # Keep a worker available while the timeout tests wait for deadlines.
        workers = min(len(groups), (os.process_cpu_count() or 1) + 1)
        if workers > 1:
            # A process that runs several batches would leak state between them in an order the seed can't repeat.
            with ProcessPoolExecutor(max_workers=workers, max_tasks_per_child=1,
                                     mp_context=multiprocessing.get_context("forkserver")) as pool:
                results = list(pool.map(execute, groups))
        else:
            results = list(map(execute, groups))
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
    for _, _, report in results:
        sys.stderr.write(report)
    count = sum(n for n, _, _ in results)
    print(f"Ran {count} tests in {time.monotonic() - start:.3f}s", file=sys.stderr)
    return all(passed for _, passed, _ in results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, help="Repeat the order of the run that printed this number")
    sys.exit(not run(ROOT / "tests", parser.parse_args().seed))
