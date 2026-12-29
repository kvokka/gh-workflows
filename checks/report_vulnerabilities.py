#!/usr/bin/env -S python3 -B
"""Print the known vulnerabilities of the tools, actions and packages that a repository pins, as Markdown.

The command reads the files as data. It asks mise audit about tools and actions, and Bun and npm about their lockfiles. Exit
status: 0 the scan is complete, also with findings, 1 a part of it could not run.
"""

import argparse
import subprocess
import sys

import processes
from vulnerabilities.render import dump, render
from vulnerabilities.scan import scan

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--json", action="store_true", help="print the data for the comment of the pull request")
    parser.add_argument("folder", nargs="?", default=".", help="repository to scan (default: the current one)")
    arguments = parser.parse_args()
    try:
        processes.stop_with_parent()
        root = processes.output(["git", "rev-parse", "--show-toplevel"], cwd=arguments.folder, text=True).strip()
        result = scan(root)
        if arguments.json:
            result["commit"] = processes.output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
            print(dump(result))
        else:
            print(render(result))
    except (OSError, subprocess.SubprocessError) as error:
        sys.exit(f"report-vulnerabilities: {error}")
    sys.exit(bool(result["failures"]))
