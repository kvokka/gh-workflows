"""Run the script that starts the private checks, with stand-ins for them."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".github/lib/principles.sh"
NAMES = ("markers", "code_file_lines", "changelog")


class Principles(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "project"
        self.checks = self.root / ".shared/plugin/hooks/git"
        self.checks.mkdir(parents=True)
        for name in ("a file.py", "guide.md"):
            (self.root / name).write_text("text\n")
        self.env = {"PATH": os.environ["PATH"], "GIT_CONFIG_GLOBAL": os.devnull}
        subprocess.run(["git", "init", "-q"], cwd=self.root, env=self.env, check=True)
        subprocess.run(["git", "add", "a file.py", "guide.md"], cwd=self.root, env=self.env, check=True)

    def run_checks(self, *failing):
        for name in NAMES:
            (self.checks / f"{name}.py").write_text(
                f"import os, sys\nprint('{name}', os.getcwd(), sys.argv[1:])\nsys.exit({int(name in failing)})\n")
        return subprocess.run(["bash", SCRIPT, ".shared/plugin"], cwd=self.root, env=self.env, text=True, capture_output=True, timeout=10)

    def test_checks_read_the_tracked_files_of_the_project(self):
        result = self.run_checks()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        folder = self.root.resolve()
        self.assertEqual(result.stdout.splitlines(), [
            f"markers {folder} []", f"code_file_lines {folder} ['a file.py', 'guide.md']", f"changelog {folder} []",
        ])

    def test_each_failure_blocks_and_the_rest_still_run(self):
        for name in NAMES:
            with self.subTest(check=name):
                result = self.run_checks(name)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout.count("::error::"), 1)
                self.assertTrue(all(other in result.stdout for other in NAMES), result.stdout)

    def test_missing_check_fails(self):
        self.run_checks()
        (self.checks / "changelog.py").unlink()
        result = subprocess.run(["bash", SCRIPT, ".shared/plugin"], cwd=self.root, env=self.env, text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 1)


if __name__ == "__main__":
    unittest.main()
