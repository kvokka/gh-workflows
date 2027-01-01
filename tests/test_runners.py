"""Runner selection and a locked install on a machine with its own mise configuration."""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_workflows import GITHUB, load

PULL = ("github.event_name == 'pull_request' && github.event.pull_request.head.repo.full_name == github.repository "
        "&& github.event.pull_request.user.type == 'User' && github.actor != 'dependabot[bot]'")
PUSH = ("github.event_name == 'push' && github.ref_type == 'branch' "
        "&& github.ref_name == github.event.repository.default_branch")
EVENTS = {"git-hooks": f"({PULL}) || ({PUSH})", "laws-and-docs": PULL, "release": PUSH}


class Runners(unittest.TestCase):
    def test_every_job_requires_a_private_caller_and_a_trusted_event(self):
        for name, events in EVENTS.items():
            workflow = load(GITHUB / f"workflows/{name}.yml")
            runner = workflow["on"]["workflow_call"]["inputs"]["runner"]
            self.assertEqual(runner["type"], "string")
            self.assertFalse(runner.get("required"))
            self.assertEqual(runner["default"], "ubuntu-latest")
            expected = f"${{{{ github.event.repository.private && ({events}) && inputs.runner || 'ubuntu-latest' }}}}"
            for job, spec in workflow["jobs"].items():
                with self.subTest(workflow=name, job=job):
                    self.assertEqual(" ".join(spec["runs-on"].split()), expected)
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

    def test_jobs_isolate_settings_before_mise_and_keep_host_installs_out_of_the_cache(self):
        for name in EVENTS:
            for job, spec in load(GITHUB / f"workflows/{name}.yml")["jobs"].items():
                if job == "no-documentation":
                    continue
                with self.subTest(workflow=name, job=job):
                    prefix = ".shared-hooks" if name == "git-hooks" else ".shared"
                    steps = spec["steps"]
                    first = next(i for i, step in enumerate(steps) if step.get("with", {}).get("path") == f"{prefix}/gh-workflows")
                    self.assertEqual(steps[first + 1]["uses"], f"./{prefix}/gh-workflows/.github/actions/isolate-mise")
                    if name == "git-hooks":
                        setup = next(s for s in steps if s.get("uses", "").startswith("jdx/mise-action@"))
                        self.assertEqual(setup["with"]["cache"], "${{ runner.environment == 'github-hosted' }}")
        setup = load(GITHUB / "actions/setup-checks/action.yml")["runs"]["steps"][0]
        self.assertEqual(setup["with"]["cache"], "${{ runner.environment == 'github-hosted' }}")

    def test_reused_runner_ignores_host_tools_but_keeps_the_project_and_installs(self):
        action = GITHUB / "actions/isolate-mise"
        step, = load(action / "action.yml")["runs"]["steps"]
        self.assertEqual(step["if"], "runner.environment == 'self-hosted'")
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder).resolve()
            project = home / "work/project"
            project.mkdir(parents=True)
            (project / "mise.toml").write_text('[env]\nFROM_PROJECT = "yes"\n')
            (project / "mise.lock").touch()
            old = home / ".config/mise/config.toml"
            old.parent.mkdir(parents=True)
            old.write_text('[tools]\nunknown-tool = "1"\n')
            (home / "mise.toml").write_text(old.read_text())
            temp = home / "temp"
            temp.mkdir()
            env = {"PATH": f"{Path(shutil.which('mise')).parent}:/usr/bin:/bin", "HOME": str(home),
                   "GITHUB_ACTION_PATH": str(action), "GITHUB_WORKSPACE": str(project), "RUNNER_TEMP": str(temp),
                   "GITHUB_ENV": str(temp / "env"), "MISE_GLOBAL_CONFIG_FILE": str(old), "MISE_DATA_DIR": str(home / "tools"),
                   "MISE_OFFLINE": "1", "MISE_YES": "1"}

            def install():
                return subprocess.run(["mise", "install", "--locked"], cwd=project, env=env, text=True, capture_output=True, timeout=5)

            initial = install()
            self.assertNotEqual(initial.returncode, 0)
            self.assertIn("unknown-tool", initial.stderr)
            subprocess.run(["bash", "-ec", step["run"]], cwd=project, env=env, check=True, timeout=5)
            env.update(line.split("=", 1) for line in (temp / "env").read_text().splitlines())
            self.assertEqual(env["MISE_DATA_DIR"], str(home / "tools"))
            for key in ("MISE_CONFIG_DIR", "MISE_GLOBAL_CONFIG_FILE", "MISE_STATE_DIR", "GH_CONFIG_DIR"):
                self.assertTrue(Path(env[key]).is_relative_to(temp), key)
            result = install()
            self.assertEqual(result.returncode, 0, result.stderr)
            values = subprocess.check_output(["mise", "env", "--json"], cwd=project, env=env, timeout=5)
            self.assertEqual(json.loads(values)["FROM_PROJECT"], "yes")
            report = project / ".shared/gh-workflows"
            report.mkdir(parents=True)
            (report / "mise.toml").write_text('[env]\nFROM_REPORT = "yes"\n')
            values = json.loads(subprocess.check_output(["mise", "env", "--json"], cwd=report, env=env, timeout=5))
            self.assertEqual(values["FROM_REPORT"], "yes")
            self.assertNotIn("FROM_PROJECT", values)
