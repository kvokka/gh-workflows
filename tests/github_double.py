"""Serve one repository to the product's GitHub client through a double of the gh program."""

import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

PROGRAM = Path(__file__).with_name("gh_program.py")


def comment(number, body, *, issue=3, login="github-actions[bot]"):
    return {"id": number, "issue": str(issue), "body": body, "user": {"login": login}}


class GitHub:
    def __init__(self, test, **state):
        directory = tempfile.TemporaryDirectory()
        test.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        gh = self.directory / "gh"
        # Without -B: a fresh Python has no bytecode of its library, and every request would compile it again.
        gh.write_text(f"#!{sys.executable} -IS\n{PROGRAM.read_text()}")
        gh.chmod(0o755)
        environment = patch.dict(os.environ, GITHUB_REPOSITORY="o/project", GH_TOKEN="synthetic",
                                 PATH=f"{directory.name}{os.pathsep}{os.environ['PATH']}")
        environment.start()
        test.addCleanup(environment.stop)
        self.save({
            "repository": "o/project", "pulls": {}, "files": {}, "mergeBases": {}, "trees": {"base": {}, "head": {}},
            "comments": [], "runs": [], "jobs": {}, "faults": {},
            "permissions": {"contents": "read", "actions": "read", "pull-requests": "write"},
        })
        self.serve(**state)

    def save(self, state):
        (self.directory / "state.json").write_text(json.dumps(state))

    def state(self, key):
        return json.loads((self.directory / "state.json").read_text())[key]

    def serve(self, **changes):
        """Change what GitHub knows and forget the earlier calls."""
        state = json.loads((self.directory / "state.json").read_text())
        if changes.keys() - state.keys():
            raise ValueError(f"Unknown state: {changes.keys() - state.keys()}")
        self.save(state | changes)
        (self.directory / "calls").write_text("")

    def calls(self):
        return (self.directory / "calls").read_text().splitlines()

    def writes(self):
        return [call for call in self.calls() if not call.startswith("GET ")]

    def bodies(self):
        return [item["body"] for item in self.state("comments")]
