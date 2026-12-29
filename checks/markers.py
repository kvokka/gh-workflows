#!/usr/bin/env -S python3 -B
"""Check that the markers of laws and owner decisions stand only in their permitted places in the Git index.

Exit status: 0 all markers are permitted, 1 one is not or the check failed.
"""

import subprocess
import sys

import processes
import settings
from markdown import MARKERS, scopes, sections

# Seconds to search the whole index. A large repository needs more than one local read.
TIMEOUT = 60


def check():
    config = settings.from_index()
    # Scan the whole index so removing an exception also checks unchanged files.
    result = processes.run(
        [
            "git",
            "grep",
            "--cached",
            "-Ilz",
            "-F",
            "-e",
            MARKERS["decisions"],
            "-e",
            MARKERS["laws"],
            "--",
        ],
        stdout=subprocess.PIPE,
        timeout=TIMEOUT,
    )
    if result.returncode == 1:
        return 0
    result.check_returncode()
    failed = False
    for path in result.stdout.decode().rstrip("\0").split("\0"):
        lines = settings.staged(path).splitlines()
        for key, marker in MARKERS.items():
            allowed = set(scopes(path, config[key]))
            permitted = {
                number
                for _, start, block in sections(lines, allowed)
                for number in range(start, start + len(block))
            }
            for number, line in enumerate(lines, 1):
                if marker in line and number not in permitted:
                    print(
                        f"{path}:{number}: {marker} is reserved for {key} in {config[key]}",
                        file=sys.stderr,
                    )
                    failed = True
    return int(failed)


if __name__ == "__main__":
    try:
        processes.stop_with_parent()
        sys.exit(check())
    except (OSError, TypeError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"check-markers: {error}")
