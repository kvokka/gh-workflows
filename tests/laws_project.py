"""A disposable repository with two revisions for the tests of the report. Its laws are invented."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMMAND = ROOT / "checks/bin/report-laws"
CONFIG = ".engineering-principles.toml"
CROWN = "\N{CROWN}"
WEB = "https://example.org/o/project"
TWO_FOLDERS = 'laws = ["laws/", "engineering/laws/"]\npresets = ["config/presets.toml", "engineering/presets.toml"]\n'


def law(text, groups="base", scope="self", files="", title="T"):
    return (f"---\ntype: Laws\ntitle: {title}\ndescription: D\nscope: {scope}\n"
            f"groups: [{groups}]\nfiles: [{files}]\n---\n\n{text}\n")


class LawsProject(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.root = self.home / "project"
        self.root.mkdir()
        self.env = {
            "PATH": os.environ["PATH"], "HOME": str(self.home), "LANG": "C.UTF-8", "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.org",
            "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.org",
        }
        self.git("init", "-q", "-b", "main")
        self.git("remote", "add", "origin", WEB + ".git")

    def git(self, *args):
        result = subprocess.run(["git", *args], cwd=self.root, env=self.env, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        return result.stdout.decode().strip()

    def files(self, tree):
        """Make the working tree hold these files alone."""
        self.git("rm", "-rqf", "--ignore-unmatch", ".")
        for name, text in tree.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)

    def commit(self, tree):
        self.files(tree)
        self.git("add", "--all")
        self.git("commit", "-q", "--allow-empty", "-m", "docs: Change")
        return self.git("rev-parse", "HEAD")

    def run_report(self, *args, status=0, cwd=None):
        result = subprocess.run([COMMAND, *args], cwd=cwd or self.root, env=self.env, text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result.stderr if status else result.stdout

    def report(self, before, after):
        """Return the report on a change, with short names for both commits."""
        self.base, self.head = self.commit(before), self.commit(after)
        body = self.run_report("--base", self.base)
        body = body.replace(self.base, "BASE").replace(self.head, "HEAD").replace(self.head[:7], "HEAD7")
        if "### Law sizes" in body:
            self.assertLess(body.index("</details>"), (body + "```diff").index("```diff"))
        return body

    def rows(self, body, name):
        """Return the cells of every row for a preset, a group or a law."""
        rows = [[cell.strip() for cell in line.strip("|").split(" | ")] for line in body.splitlines() if line.startswith("| ")]
        return [row[1:] for row in rows if row[0].strip("*").removeprefix("[").split("]")[0] == f"`{name}`"]
