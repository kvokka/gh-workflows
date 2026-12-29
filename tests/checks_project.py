"""A disposable project for the tests of the checks for hk."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "checks/bin"
CONFIG = ".engineering-principles.toml"
CROWN, SCALES = "\N{CROWN}", "\N{SCALES}"


def toml(settings):
    """Write settings as TOML. JSON spells strings, numbers, booleans and lists the same way."""
    def value(item):
        if isinstance(item, dict):
            return "{" + ", ".join(f"{key} = {value(entry)}" for key, entry in item.items()) + "}"
        return json.dumps(item)

    return "".join(f"{key} = {value(item)}\n" for key, item in settings.items())


class Project(unittest.TestCase):
    """A repository of a test with one check to run in it."""

    command = ""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "project"
        self.root.mkdir()
        self.env = {"PATH": os.environ["PATH"], "HOME": temp.name, "GIT_CONFIG_NOSYSTEM": "1"}
        self.git("init", "-q")

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, env=self.env, timeout=5)

    def stage(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data.encode() if isinstance(data, str) else data)
        self.git("add", "-f", "--", name)
        return path

    def run_check(self, status, *args):
        result = subprocess.run([BIN / self.command, *args], cwd=self.root, env=self.env, text=True,
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, status, result.stderr)
        self.assertEqual(bool(result.stderr), bool(status), "A violation needs a message")
        self.assertNotIn("Traceback", result.stderr)
        return result.stderr
