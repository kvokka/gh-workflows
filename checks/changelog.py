#!/usr/bin/env -S python3 -B
"""Check the staged changelog and its archives by major release, if the project's settings ask for a changelog.

Exit status: 0 the layout is right or the project has no changelog, 1 it is wrong or the check failed.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

import processes
import settings
from markdown import headings

ROOT = Path("CHANGELOG.md")
HISTORY = Path("engineering/changelog_history")
INDEX = "Earlier releases"
VERSION = re.compile(r"v?(0|[1-9][0-9]*)\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9.+-]+)?")


def staged_files():
    entries = processes.output(["git", "ls-files", "--stage", "-z", "--", ROOT, HISTORY])
    files = set()
    for entry in entries.split(b"\0"):
        if not entry:
            continue
        mode, name = entry.split(b"\t", 1)
        path = Path(os.fsdecode(name))
        if not mode.startswith(b"100") or not mode.endswith(b" 0"):
            raise ValueError(f"{path}: stage a regular file without merge conflicts")
        files.add(path)
    return files


def releases(path, files):
    if path not in files:
        raise ValueError(f"{path}: stage the file with the changelog")
    lines = settings.staged(path.as_posix()).splitlines()
    current = None
    pending = False
    for index, names in headings(lines):
        if not lines[index].lstrip().startswith(("## ", "##\t")):
            continue
        title = names[-1]
        if path == ROOT and title == INDEX:
            if current is None:
                raise ValueError(f"{path}: add the current release before ## {INDEX}")
            return current, lines[index + 1:]
        if path == ROOT and title in ("Unreleased", "[Unreleased]") and current is None and not pending:
            pending = True
            continue
        label = title.split(maxsplit=1)[0] if title else ""
        if label.startswith("[") and label.endswith("]"):
            label = label[1:-1]
        match = VERSION.fullmatch(label)
        if not match:
            raise ValueError(f"{path}:{index + 1}: expected a release heading such as ## 42.0.0")
        major = int(match[1])
        if path != ROOT and path.stem != str(major):
            raise ValueError(f"{path}:{index + 1}: keep releases for major {path.stem} here")
        if current is not None and major != current:
            old = min(major, current)
            raise ValueError(f"{path}: move {old}.x notes to {HISTORY}/{old}.md "
                             f"and link the archive under ## {INDEX}")
        current = major
    if current is None and not pending:
        raise ValueError(f"{path}: add a release heading")
    return current, []


def check():
    if not settings.from_index()["changelog"]:
        return
    files = staged_files()
    current, links = releases(ROOT, files)
    archived = set()
    for line in links:
        if not line.strip():
            continue
        match = re.match(r"- \[(0|[1-9][0-9]*)\.x\]", line)
        if not match or line != f"- [{match[1]}.x]({HISTORY}/{match[1]}.md)":
            raise ValueError(f"{ROOT}: expected a link such as - [41.x]({HISTORY}/41.md)")
        path = HISTORY / f"{match[1]}.md"
        if path in archived or int(match[1]) >= current:
            raise ValueError(f"{ROOT}: check the major version and duplicate links for {path}")
        releases(path, files)
        archived.add(path)
    for path in files - archived:
        if path.parent == HISTORY and path.suffix == ".md" and path.stem.isdecimal():
            raise ValueError(f"{ROOT}: add the missing link to {path} under ## {INDEX}")


if __name__ == "__main__":
    try:
        processes.stop_with_parent()
        check()
    except (ValueError, TypeError, OSError, subprocess.SubprocessError) as error:
        sys.exit(f"check-changelog: {error}")
