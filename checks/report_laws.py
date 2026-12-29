#!/usr/bin/env -S python3 -B
"""Print a Markdown report on the laws, owner decisions and documentation that the current branch changes.

The report compares the working tree, or --head, with the commit where the branch left --base. It reads this
repository alone. Exit status: 0 the report is complete, also when it is empty, 1 it failed.
"""

import argparse
import re
import subprocess
import sys
import tempfile

import processes
from laws.labels import Links
from laws.report import report
from laws.repository import Repository
from markdown_code import code_span

REMOTE = re.compile(r"(?:[a-z+]+://(?:[^@/]+@)?|[^@/]+@)(?P<host>[^:/]+)(?::\d+/|[:/])(?P<path>.+?)(?:\.git)?/?")


def web_address(repository):
    """Return the address of the repository on the web, without the credentials a remote can hold."""
    try:
        remote = repository.git("remote", "get-url", "origin").decode().strip()
    except subprocess.CalledProcessError:
        return None
    match = REMOTE.fullmatch(remote)
    return f"https://{match['host']}/{match['path']}" if match else None


def main(arguments):
    repository = Repository()
    head = repository.commit(arguments.head or "HEAD")
    base = repository.merge_base(arguments.base, head)
    url = web_address(repository)
    with tempfile.TemporaryDirectory(prefix="report-laws-") as directory:
        tree = None if arguments.head else repository.worktree(directory)
        name = code_span(head[:7]) + (" and uncommitted changes" if tree else "")
        body = report(repository, base, tree or head, Links(url, tree), name)
    if body:
        print(body)
    else:
        print("This change concerns no law, owner decision, preset or document.", file=sys.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", default="origin/HEAD", help="branch or commit to compare with (default: %(default)s)")
    parser.add_argument("--head", help="commit to report on, without the working tree")
    try:
        processes.stop_with_parent()
        main(parser.parse_args())
    except subprocess.CalledProcessError as error:
        sys.exit(f"report-laws: {' '.join(map(str, error.cmd[:2]))} failed: {(error.stderr or b'').decode(errors='replace').strip()}")
    except (OSError, RuntimeError, TypeError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"report-laws: {error}")
