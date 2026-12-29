"""Check conventions that every workflow and action shares."""

import json
import re
import subprocess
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
            if not {"pull_request", "pull_request_target"} & set(data.get("on", {})):
                continue
            checked += 1
            with self.subTest(file=name):
                concurrency = data.get("concurrency", {})
                self.assertIs(concurrency.get("cancel-in-progress"), True)
                self.assertIn("github.event.pull_request.number", concurrency["group"])
        self.assertGreater(checked, 0)

    def test_global_hooks_have_one_pin_that_renovate_updates(self):
        settings = json.loads((GITHUB.parent / "renovate.json").read_text())
        manager, = settings["customManagers"]
        workflow = GITHUB / "workflows/git-hooks.yml"
        self.assertRegex(str(workflow.relative_to(GITHUB.parent)), manager["managerFilePatterns"][0].strip("/"))
        # Renovate writes a named group without the P of Python.
        pattern = manager["matchStrings"][0].replace("(?<", "(?P<")
        found, = re.finditer(pattern, workflow.read_text())
        pins = [step["with"]["ref"] for step in steps(self.files["workflows/git-hooks.yml"])
                if step.get("with", {}).get("repository") == "kvokka/dotfiles"]
        self.assertEqual(pins, [found["currentDigest"]])

    def test_reports_run_their_own_pinned_tools(self):
        pinned = tomllib.loads((GITHUB.parent / "mise.toml").read_text())["tools"]
        for name in ("environment", "performance"):
            with self.subTest(action=name):
                setup, report = steps(self.files[f"actions/{name}/action.yml"])
                self.assertTrue(setup["uses"].startswith("jdx/mise-action@"))
                # Without this directory, the action would read mise.toml from the workspace of the caller.
                self.assertEqual(setup["with"]["working_directory"], "${{ github.action_path }}/../../..")
                tools = re.fullmatch(r'mise -C "\$GITHUB_ACTION_PATH/\.\./\.\./\.\." exec (.+) -- python3 .+', report["run"])
                self.assertLessEqual({"python", "gh"}, set(tools[1].split()))
                self.assertLessEqual(set(tools[1].split()), pinned.keys())
                self.assertEqual(report["env"]["MISE_LOCKED"], "1")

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
        self.assertEqual(checked, 1)


if __name__ == "__main__":
    unittest.main()
