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

    def test_renovate_updates_the_only_pin_of_each_shared_repository(self):
        managers = json.loads((GITHUB.parent / "renovate.json").read_text())["customManagers"]
        for name, repository in (("git-hooks", "kvokka/dotfiles"), ("engineering-principles", "kvokka/engineering-principles")):
            with self.subTest(workflow=name):
                file = GITHUB / f"workflows/{name}.yml"
                manager, = (entry for entry in managers
                            if re.search(entry["managerFilePatterns"][0].strip("/"), str(file.relative_to(GITHUB.parent))))
                # Renovate writes a named group without the P of Python.
                found, = re.finditer(manager["matchStrings"][0].replace("(?<", "(?P<"), file.read_text())
                data = self.files[f"workflows/{name}.yml"]
                pins = {step["with"]["ref"].replace("${{ env.ENGINEERING_PRINCIPLES_SHA }}", data.get("env", {}).get("ENGINEERING_PRINCIPLES_SHA", ""))
                        for step in steps(data) if step.get("with", {}).get("repository") == repository}
                self.assertEqual(pins, {found["currentDigest"]})

    def test_writing_job_never_checks_out_the_pull_request(self):
        jobs = self.files["workflows/engineering-principles.yml"]["jobs"]
        self.assertIn("github.event_name == 'pull_request_target'", jobs["reports"]["if"])
        self.assertIn("github.event_name == 'pull_request'", jobs["documentation"]["if"])
        self.assertNotIn("write", jobs["documentation"]["permissions"].values())
        for step in jobs["reports"]["steps"]:
            if step.get("uses", "").startswith("actions/checkout@"):
                self.assertIn(step["with"]["repository"], ("${{ fromJSON(toJSON(job)).workflow_repository }}", "kvokka/engineering-principles"))
                self.assertIs(step["with"]["persist-credentials"], False)

    def test_deploy_key_is_checked_without_showing_it(self):
        key = "".join(f"-----{edge} OPENSSH PRIVATE KEY-----\n{text}" for edge, text in (("BEGIN", "synthetic\n"), ("END", "")))
        for value, message in ((key, None), ("", "is missing"), ("synthetic", "whole private key"), (key[:50], "whole private key")):
            with self.subTest(message=message):
                result = subprocess.run(["bash", GITHUB / "lib/deploy-key.sh"], env={"PATH": "/usr/bin:/bin", "KEY": value},
                                        text=True, capture_output=True, timeout=5)
                self.assertEqual(result.returncode, 1 if message else 0)
                self.assertNotIn("synthetic", result.stdout + result.stderr)
                self.assertIn(message or "", result.stdout)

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
