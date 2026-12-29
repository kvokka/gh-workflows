"""Read two revisions of a repository through Git. Nothing is checked out or executed."""

import os
import subprocess
from functools import cache
from pathlib import Path

import processes

# Seconds for one Git command. A comparison of two revisions reads every changed file.
TIMEOUT = 60


class Repository:
    def __init__(self, path=".", env=None):
        self.path = path
        self.env = {**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_OPTIONAL_LOCKS": "0", **(env or {})}
        # The caches belong to this object, since a second repository can have the same names.
        self.files = cache(self.files)
        self.read = cache(self.read)

    def git(self, *args):
        return processes.output(["git", *args], cwd=self.path, env=self.env, timeout=TIMEOUT, stderr=subprocess.PIPE)

    def commit(self, name):
        try:
            return self.git("rev-parse", "--verify", "--quiet", "--end-of-options", f"{name}^{{commit}}").decode().strip()
        except subprocess.CalledProcessError:
            raise ValueError(f"No commit {name!r} in this repository") from None

    def merge_base(self, base, head):
        try:
            return self.git("merge-base", self.commit(base), self.commit(head)).decode().strip()
        except subprocess.CalledProcessError:
            raise ValueError(f"{base} and {head} have no common commit in this repository. Fetch the full history") from None

    def files(self, revision):
        """Return the mode of each file by path."""
        entries = self.git("ls-tree", "-r", "-z", "--full-tree", revision).split(b"\0")
        rows = (entry.split(b"\t", 1) for entry in entries if entry)
        return {os.fsdecode(path): fields.split()[0].decode() for fields, path in rows}

    def read(self, path, revision):
        """Return the text of a file, or None if the revision lacks it."""
        if self.files(revision).get(path) in (None, "160000"):
            return None
        return self.git("cat-file", "blob", f"{revision}:{path}").decode("utf-8", "replace")

    def listing(self, revision, directory):
        """Return the regular files below a directory that ends with a slash."""
        return [path for path, mode in self.files(revision).items() if path.startswith(directory) and mode.startswith("100")]

    def changes(self, base, head):
        """Return the changed files with their earlier path, sorted like the list on GitHub."""
        fields = iter(os.fsdecode(self.git("diff-tree", "-r", "-z", "-M", "--no-ext-diff", "--name-status", base, head)).split("\0")[:-1])
        result = []
        for status in fields:
            name = next(fields)
            old = name
            if status[0] == "R":
                name = next(fields)
            result.append(Change(old, name, status[0]))
        return sorted(result, key=lambda change: change.new)

    def worktree(self, directory):
        """Save the working tree as a tree in a separate object directory. Return None if it matches HEAD."""
        if not self.git("status", "--porcelain", "-z", "--untracked-files=all"):
            return None
        objects = self.git("rev-parse", "--path-format=absolute", "--git-path", "objects").decode().rstrip("\n")
        self.env |= {
            "GIT_INDEX_FILE": str(Path(directory) / "index"), "GIT_OBJECT_DIRECTORY": str(directory),
            "GIT_ALTERNATE_OBJECT_DIRECTORIES": objects,
        }
        self.git("read-tree", "HEAD")
        self.git("add", "--all", ":/")
        return self.git("write-tree").decode().strip()


class Change:
    def __init__(self, old, new, status):
        self.old, self.new = old, new
        self.added, self.removed = status == "A", status == "D"
        self.moved = old != new
