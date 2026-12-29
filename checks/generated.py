"""Recognize files that a tool writes."""

import os
import re
from pathlib import Path

import processes

LOCKFILE = re.compile(r"(?:.*[.-])?lock(?:\..+)?", re.IGNORECASE)
# A comment at the top, such as "@generated" or "This file is maintained automatically".
MARK = re.compile(rb"(?im)^\s*(?://+|#+|/\*+|\*|--|;)[^\n]*(?:generated\b|\bautomatically\b)")


def attributed(names, attributes, *options):
    """Return the files that .gitattributes marks with one of these attributes."""
    result = processes.output(
        ["git", "check-attr", *options, "-z", "--stdin", *attributes],
        data=b"".join(os.fsencode(name) + b"\0" for name in names),
    )
    fields = iter(os.fsdecode(result).split("\0")[:-1])
    return {name for name, _, value in zip(fields, fields, fields, strict=True) if value in ("set", "true")}


def lockfiles(names):
    """Return the lockfiles that carry a mark of their tool. The name alone can belong to a page about locks."""
    names = [name for name in names if LOCKFILE.fullmatch(Path(name).name)]
    if not names:
        return set()
    marked = attributed(names, ["linguist-generated"])
    for name in names:
        with Path(name).open("rb") as file:
            if MARK.search(file.read(1024)):
                marked.add(name)
    return marked
