"""Check conventions that every workflow and action shares."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path

GITHUB = Path(__file__).resolve().parents[1] / ".github"
FILES = sorted([*GITHUB.glob("workflows/*.y*ml"), *GITHUB.glob("actions/*/action.y*ml")])


def load(path):
    return json.loads(subprocess.check_output(["yq", "-o=json", ".", path]))


def steps(data):
    owners = data["jobs"].values() if "jobs" in data else [data["runs"]]
    return [step for owner in owners for step in owner.get("steps", [])]


class Workflows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = {str(path.relative_to(GITHUB)): load(path) for path in FILES}

    def test_external_actions_use_exact_releases(self):
        versions = {}
        for name, data in self.files.items():
            for step in steps(data):
                uses = step.get("uses", "./")
                if uses.startswith("./"):
                    continue
                with self.subTest(file=name, uses=uses):
                    self.assertRegex(uses, r"@(?:v\d+\.\d+\.\d+|[0-9a-f]{40})$")
                action, _, version = uses.partition("@")
                versions.setdefault("/".join(action.split("/")[:2]), set()).add(version)
        self.assertTrue(versions)
        for action, used in versions.items():
            self.assertEqual(len(used), 1, f"{action} has several versions")

    def test_scripts_stay_in_their_own_files(self):
        for name, data in self.files.items():
            for step in steps(data):
                with self.subTest(file=name, step=step.get("name")):
                    self.assertNotIn("\n", step.get("run", "").strip())

    def test_new_run_cancels_the_superseded_check(self):
        checked = 0
        for name, data in self.files.items():
            if "pull_request" not in data.get("on", {}):
                continue
            checked += 1
            called = [job.get("uses") for job in data["jobs"].values()]
            if len(called) == 1 and called[0]:
                # A shared workflow cancels its own runs.
                data = self.files[called[0].removeprefix("./.github/")]
            with self.subTest(file=name):
                concurrency = data.get("concurrency", {})
                self.assertIs(concurrency.get("cancel-in-progress"), True)
                self.assertIn("github.event.pull_request.number", concurrency["group"])
        self.assertGreater(checked, 0)

    def test_reports_run_their_own_pinned_tools(self):
        pinned = tomllib.loads((GITHUB.parent / "mise.toml").read_text())["tools"]
        for name in ("environment", "laws", "performance", "vulnerabilities"):
            with self.subTest(action=name):
                setup, report = steps(self.files[f"actions/{name}/action.yml"])
                self.assertTrue(setup["uses"].startswith("jdx/mise-action@"))
                # Without this directory, the action would read mise.toml from the workspace of the caller.
                self.assertEqual(setup["with"]["working_directory"], "${{ github.action_path }}/../../..")
                tools = re.fullmatch(r'mise -C "\$GITHUB_ACTION_PATH/\.\./\.\./\.\." exec (.+) -- (?:python3|bash) .+', report["run"])
                self.assertLessEqual({"python", "yq"} if name == "vulnerabilities" else {"python", "gh"}, set(tools[1].split()))
                self.assertLessEqual(set(tools[1].split()), pinned.keys())
                self.assertEqual(report["env"]["MISE_LOCKED"], "1")

    def test_renovate_updates_the_only_pin_of_the_global_hooks(self):
        manager, = json.loads((GITHUB.parent / "renovate.json").read_text())["customManagers"]
        file = GITHUB / "workflows/git-hooks.yml"
        self.assertRegex(str(file.relative_to(GITHUB.parent)), manager["managerFilePatterns"][0].strip("/"))
        # Renovate writes a named group without the P of Python.
        found, = re.finditer(manager["matchStrings"][0].replace("(?<", "(?P<"), file.read_text())
        pins = [step["with"]["ref"] for step in steps(self.files["workflows/git-hooks.yml"])
                if step.get("with", {}).get("repository") == "kvokka/dotfiles"]
        self.assertEqual(pins, [f"${{{{ inputs.dotfiles || '{found['currentDigest']}' }}}}"])

    def test_preset_finds_the_pins_of_a_project(self):
        preset = json.loads((GITHUB.parent / "default.json").read_text())
        line = re.search(r'^"http:gh-workflows" = .*$', (GITHUB.parent / "README.md").read_text(), re.MULTILINE)[0]
        files = {"mise.toml": line.replace("REVISION", "a" * 40), ".vale.ini": (GITHUB.parent / ".vale.ini").read_text()}
        for manager, (name, text) in zip(preset["customManagers"], files.items(), strict=True):
            with self.subTest(file=name):
                self.assertRegex(name, manager["managerFilePatterns"][0].strip("/"))
                found, = re.finditer(manager["matchStrings"][0].replace("(?<", "(?P<"), text)
                self.assertIn(found["currentDigest"], text)

    def test_commands_are_on_the_path_of_this_repository(self):
        """The hook at the end of a session looks them up by name. Anywhere else they come from the action, never from a project."""
        root = GITHUB.parent
        commands = sorted(path.name for path in (root / "checks/bin").iterdir())
        with tempfile.TemporaryDirectory() as project:
            # A project under test can have programs with the same names.
            for name in commands:
                program = Path(project, "checks/bin", name)
                program.parent.mkdir(parents=True, exist_ok=True)
                program.write_text("#!/bin/sh\n")
                program.chmod(0o755)
            Path(project, "mise.toml").write_text('[env]\n_.path = ["checks/bin"]\n')
            env = {"HOME": os.environ["HOME"], "PATH": f"{Path(shutil.which('mise')).parent}:/usr/bin:/bin", "MISE_LOCKED": "1", "MISE_OFFLINE": "1",
                   "MISE_CONFIG_DIR": project, "MISE_STATE_DIR": f"{project}/state"}
            found = subprocess.check_output(["mise", "-C", root, "exec", "python", "--", "sh", "-c", 'for name; do command -v "$name"; done', "sh", *commands],
                                            cwd=project, env=env, text=True)
        self.assertEqual(found.split(), [str(root / "checks/bin" / name) for name in commands])

    def test_actions_start_the_commands_by_their_path(self):
        names = "|".join(path.name for path in (GITHUB.parent / "checks/bin").iterdir())
        for path in (*FILES, *GITHUB.glob("**/*.sh")):
            code = "\n".join(line for line in path.read_text().splitlines() if not line.lstrip().startswith(("#", "description:")))
            with self.subTest(file=path.name):
                self.assertNotRegex(code, rf"(?<![/\w-])(?:{names})(?![\w-])")

    def test_writing_job_gets_the_pull_request_as_data_alone(self):
        jobs = self.files["workflows/laws-and-docs.yml"]["jobs"]
        writing = [name for name, job in jobs.items() if "write" in job["permissions"].values()]
        self.assertEqual(writing, ["report"])
        checkout, action = jobs["report"]["steps"]
        self.assertEqual(checkout["with"]["repository"], "${{ fromJSON(toJSON(job)).workflow_repository }}")
        self.assertIs(checkout["with"]["persist-credentials"], False)
        self.assertEqual(action["uses"], "./.shared/gh-workflows/.github/actions/laws")
        self.assertEqual(action["with"], {"vulnerabilities": "${{ needs.vulnerabilities.outputs.result }}"})
        self.assertFalse([step for step in steps(self.files["actions/laws/action.yml"]) if "checkout" in step.get("uses", "")])
        # GitHub would paste an expression in a script into its code.
        self.assertNotIn("${{", steps(self.files["actions/laws/action.yml"])[-1]["run"])

    def test_scan_only_informs(self):
        jobs = self.files["workflows/laws-and-docs.yml"]["jobs"]
        self.assertEqual(jobs["vulnerabilities"]["permissions"], {"contents": "read"})
        for step in jobs["vulnerabilities"]["steps"]:
            self.assertIs(step["continue-on-error"], True)
        self.assertIn("!cancelled()", jobs["report"]["if"])

    def test_documentation_is_checked_unless_a_project_says_otherwise(self):
        data = self.files["workflows/laws-and-docs.yml"]
        self.assertIs(data["on"]["workflow_call"]["inputs"]["documentation"]["default"], True)
        self.assertTrue(data["jobs"]["documentation"]["if"].startswith("${{ inputs.documentation &&"))
        self.assertTrue(data["jobs"]["no-documentation"]["if"].startswith("${{ !inputs.documentation &&"))

    def test_examples_of_the_readme_call_what_exists(self):
        examples = re.findall(r"```yaml\n(name: .*?)```", (GITHUB.parent / "README.md").read_text(), re.DOTALL)
        self.assertGreater(len(examples), 3)
        for example in examples:
            data = json.loads(subprocess.run(["yq", "-o=json", "."], input=example, text=True, capture_output=True, check=True).stdout)
            calls = [job.get("uses") for job in data["jobs"].values()] + [step["uses"] for step in steps(data)]
            for uses in filter(lambda uses: uses and uses.startswith("kvokka/"), calls):
                with self.subTest(uses=uses):
                    path, _, revision = uses.removeprefix("kvokka/gh-workflows/.github/").partition("@")
                    self.assertEqual(revision, "REVISION")
                    self.assertIn(path if path.endswith(".yml") else f"{path}/action.yml", self.files)
        here = (GITHUB / "workflows/laws-and-docs-here.yml").read_text().partition("\non:")[2]
        self.assertIn(here.replace("./.github/", "kvokka/gh-workflows/.github/").replace("docs.yml", "docs.yml@REVISION"),
                      "\n".join(examples))

    def test_nothing_uses_the_event_that_public_repositories_block(self):
        for path in (*FILES, GITHUB.parent / "README.md"):
            with self.subTest(file=path.name):
                self.assertNotIn("pull_request_target", path.read_text())

    def test_no_workflow_needs_a_secret(self):
        for path in FILES:
            with self.subTest(file=path.name):
                self.assertNotIn("secrets.", path.read_text())

    def test_cache_keys_follow_content_and_tool_versions(self):
        checked = 0
        for name, data in self.files.items():
            for step in steps(data):
                uses = step.get("uses", "")
                # The combined action skips saving after a failed check.
                self.assertFalse(uses.startswith("actions/cache@"), name)
                if not uses.startswith("actions/cache/restore@"):
                    continue
                checked += 1
                with self.subTest(file=name):
                    key = step["with"]["key"]
                    self.assertNotIn("sha", re.sub(r"hashFiles\([^)]*\)", "", key))
                    for tools in ("'mise.toml'", "'mise.lock'"):
                        self.assertIn(tools, key)
        self.assertEqual(checked, 2)


if __name__ == "__main__":
    unittest.main()
