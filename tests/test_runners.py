"""The caller chooses the runner. Reusable workflows inherit the runner's mise directories."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_workflows import GITHUB, load, steps


class Runners(unittest.TestCase):
    def test_every_job_uses_the_callers_label_verbatim(self):
        for name in ("git-hooks", "laws-and-docs", "release"):
            workflow = load(GITHUB / f"workflows/{name}.yml")
            runner = workflow["on"]["workflow_call"]["inputs"]["runner"]
            self.assertEqual(runner["type"], "string")
            self.assertFalse(runner.get("required"))
            self.assertEqual(runner["default"], "ubuntu-latest")
            for job, spec in workflow["jobs"].items():
                with self.subTest(workflow=name, job=job):
                    self.assertEqual(spec["runs-on"], "${{ inputs.runner }}")
                    self.assertNotIn("container", spec)
                    self.assertNotIn("services", spec)

    def test_this_repository_never_opts_in(self):
        for path in (GITHUB / "workflows").glob("*.yml"):
            workflow = load(path)
            if "workflow_call" in workflow["on"]:
                continue
            for job in workflow["jobs"].values():
                if "uses" in job:
                    self.assertNotIn("runner", job.get("with", {}))
                else:
                    self.assertEqual(job["runs-on"], "ubuntu-latest")

    def test_mise_uses_the_runners_installations_and_the_actions_cache(self):
        for path in ("workflows/git-hooks.yml", "actions/setup-checks/action.yml", "actions/laws/action.yml",
                     "actions/vulnerabilities/action.yml", "actions/release/action.yml"):
            with self.subTest(path=path):
                setup, = [step for step in steps(load(GITHUB / path)) if step.get("uses", "").startswith("jdx/mise-action@")]
                options = setup.get("with", {})
                self.assertNotIn("mise_dir", options)
                self.assertIs(options.get("cache", True), True)
                # mise-action saves the tool cache during installation.
                self.assertIs(options.get("install", True), True)

    def test_reports_and_release_reuse_the_same_locked_tools_across_job_homes(self):
        actions = ("laws", "vulnerabilities", "release")
        setups = [steps(load(GITHUB / f"actions/{name}/action.yml"))[0] for name in actions]
        self.assertEqual(set(step["with"]["install_args"] for step in setups), {"python yq gh"})
        tools = setups[0]["with"]["install_args"].split()
        installed = {name: Path(subprocess.check_output(["mise", "where", name], text=True).strip()) for name in tools}
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for path in ("mise.toml", "mise.lock"):
                shutil.copy(GITHUB.parent / path, root)
            for job in actions:
                home = root / job
                home.mkdir()
                env = {"HOME": str(home), "PATH": f"{Path(shutil.which('mise')).parent}:/usr/bin:/bin",
                       "MISE_SHARED_INSTALL_DIRS": os.pathsep.join(sorted({str(p.parents[1]) for p in installed.values()})),
                       "MISE_OFFLINE": "1", "MISE_YES": "1"}
                subprocess.run(["mise", "install", "--locked", *tools], cwd=root, env=env, timeout=5, check=True, capture_output=True)
                for name, expected in installed.items():
                    actual = subprocess.check_output(["mise", "where", name], cwd=root, env=env, text=True, timeout=5)
                    self.assertEqual(Path(actual.strip()), expected)
