"""Run the project checks action against a disposable mise project."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ACTION = Path(__file__).resolve().parents[1] / ".github/actions/checks/action.yml"


class ProjectChecks(unittest.TestCase):
    def test_job_timeouts_include_setup(self):
        workflows = ACTION.parents[2] / "workflows"
        for path in workflows.glob("*.y*ml"):
            with self.subTest(workflow=path.name):
                missing = subprocess.check_output([
                    "yq", "-r", '.jobs | to_entries[] | select(.value.runs-on and '
                    '(.value.timeout-minutes == null)) | .key', path,
                ], text=True)
                self.assertFalse(missing, f"Jobs without a timeout: {missing}")

    @classmethod
    def setUpClass(cls):
        cls.command = subprocess.check_output(
            ["yq", "-r", ".runs.steps[0].run", ACTION], text=True,
        )
        cls.default = subprocess.check_output(
            ["yq", "-r", ".inputs.task.default", ACTION], text=True,
        ).strip()

    def run_task(self, script, task=None, *, budgets=None, tasks=None):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "expected.txt").write_text("original\n")
            env = os.environ.copy()
            for name in ("CI_BUDGET_SECONDS", "TEST_BUDGET_SECONDS"):
                env.pop(name, None)
            values = "".join(f'{key} = "{value}"\n' for key, value in (budgets or {}).items())
            (root / "mise.toml").write_text('[task_config]\nincludes = ["tasks.toml"]\n[env]\n' + values)
            (root / "tasks.toml").write_text(
                tasks or f"[{task or 'check'}]\nrun = '''{script}'''\n"
            )
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            subprocess.run(["git", "add", "."], cwd=root, check=True)
            subprocess.run(
                ["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=Test",
                 "-c", "user.email=test@example.org", "commit", "-qm", "test: fixture"],
                cwd=root, check=True,
            )
            return subprocess.run(
                ["bash", "-eo", "pipefail", "-c", self.command], cwd=root,
                env={**env, "TASK": task or self.default,
                     "COLLECT_FAILURES": "true", "GITHUB_ACTION_PATH": str(ACTION.parent),
                     "MISE_TRUSTED_CONFIG_PATHS": directory},
                text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                timeout=10,
            )

    def test_budgets(self):
        result = self.run_task('echo "$CI_BUDGET_SECONDS/$TEST_BUDGET_SECONDS"',
                               budgets={"TEST_BUDGET_SECONDS": 3})
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("300/3", result.stdout)
        result = self.run_task("echo should-not-run", budgets={"TEST_BUDGET_SECONDS": 0})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("TEST_BUDGET_SECONDS", result.stdout)
        self.assertNotIn("should-not-run", result.stdout)
        result = self.run_task("sleep 30", budgets={"CI_BUDGET_SECONDS": 1})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("timed out", result.stdout.lower())

    def test_independent_failures(self):
        result = self.run_task("", tasks="""[check]
depends = ["first", "second"]
[first]
run = "exit 3"
[second]
run = "sleep 0.2 && exit 4"
""")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("status 3", result.stdout)
        self.assertIn("status 4", result.stdout)

    def test_per_test_deadline(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            # The runner cuts a class this long into batches.
            (root / "test_peer.py").write_text("""import unittest
class Peer(unittest.TestCase):
    pass
for number in range(9):
    setattr(Peer, f"test_{number}", lambda self, number=number: print(f"peer {number} ran"))
""")
            (root / "test_slow.py").write_text("""import time, unittest
class Example(unittest.TestCase):
    def test_a(self):
        time.sleep(30)
    def test_b(self):
        pass
    @classmethod
    def tearDownClass(cls):
        print("class finished")
""")
            def run_suite(per_test, total):
                return subprocess.run(
                    ["mise", "exec", "--", "python3", "-B", "-c",
                     "from run import run; import sys; sys.exit(not run(sys.argv[1]))", directory],
                    env={**os.environ, "TEST_BUDGET_SECONDS": per_test, "CI_BUDGET_SECONDS": total},
                    cwd=Path(__file__).parent, text=True, capture_output=True, timeout=8,
                )

            result = run_suite("1", "5")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Test time budget exceeded", result.stderr)
            self.assertIn("class finished", result.stdout)
            for number in range(9):
                self.assertEqual(result.stdout.count(f"peer {number} ran"), 1)
            self.assertIn("Ran 11 tests", result.stderr)
            result = run_suite("5", "1")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Project check time budget exceeded", result.stderr)
            self.assertNotIn("class finished", result.stdout)

    def test_untracked_build_output(self):
        result = self.run_task("echo built > output.txt")
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_custom_task_failure(self):
        result = self.run_task("echo failed-check; exit 1", task="verify")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("failed-check", result.stdout)

    def test_changed_checkout(self):
        for script in (
            "echo changed > expected.txt",
            "echo changed > expected.txt && git add expected.txt",
            "echo changed > expected.txt && git add expected.txt && echo original > expected.txt",
            "git rm --cached -q expected.txt",
        ):
            with self.subTest(script=script):
                result = self.run_task(script)
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertIn("::error::", result.stdout)
                self.assertIn("expected.txt", result.stdout)
