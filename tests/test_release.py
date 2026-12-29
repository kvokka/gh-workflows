"""Check the settings and scripts of the release workflow against a double of the gh program."""

import json
import os
import subprocess
import tempfile
import unittest
from base64 import b64encode
from pathlib import Path

from test_workflows import GITHUB, load

ROOT = GITHUB.parent
BOT = "github-actions[bot]"
# A gh with the few answers the scripts need. It applies --jq with the real jq and keeps the state in a file.
GH = r"""#!/usr/bin/env python3
import json, pathlib, subprocess, sys
file = pathlib.Path(__file__).with_name("state.json")
state, args = json.loads(file.read_text()), sys.argv[1:]
drafts = [r for r in state["releases?"] if r["draft"]]
if args[:2] == ["release", "upload"]:
    release, = [r for r in drafts if r["tag_name"] == args[2]]
    if state.pop("fault", None):
        file.write_text(json.dumps(state)); sys.exit("HTTP 502")
    assert "--clobber" in args
    release["assets"] = [pathlib.Path(name).name for name in args[4:]]
elif args[:2] == ["release", "edit"]:
    release, = [r for r in drafts if r["tag_name"] == args[2]]
    release["draft"] = args[3] != "--draft=false"
    release["body"] = args[args.index("--notes") + 1] if "--notes" in args else release["body"]
elif "DELETE" in args:
    state["releases?"] = [r for r in state["releases?"] if not args[-1].endswith(f"/{r['id']}")]
else:
    path = args[-3] if args[1] == "--paginate" else args[1]
    answer, = [state[key] for key in ("graphql", "contents", "pulls", "generate-notes", "releases?") if key in path]
    sys.exit(subprocess.run(["jq", "-r", args[args.index("--jq") + 1]], input=json.dumps(answer), text=True).returncode)
file.write_text(json.dumps(state))
"""


def encoded(**settings):
    return b64encode(json.dumps(settings).encode()).decode()


def draft(number, tag="v1.1.0", commit="merge", login=BOT):
    return {"id": number, "tag_name": tag, "target_commitish": commit, "draft": True, "author": {"login": login}, "assets": [],
            "body": "From the pull request"}


class Release(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.state = self.folder / "state.json"
        (self.folder / "gh").write_text(GH)
        (self.folder / "gh").chmod(0o755)
        (self.folder / "dist").mkdir()
        (self.folder / "dist/a file.tar.gz").touch()

    def run_script(self, name, state=None, *, status=0):
        if state is not None:
            self.state.write_text(json.dumps(state))
        env = {"PATH": f"{self.folder}:{os.environ['PATH']}", "GH_REPO": "o/project", "GITHUB_SHA": "head", "COMMIT": "merge",
               "GITHUB_WORKSPACE": str(self.folder), "GITHUB_OUTPUT": str(self.folder / "output")}
        result = subprocess.run(["bash", GITHUB / f"actions/release/{name}.sh"], env=env, text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, status, result.stderr)
        return result.stdout

    def find(self, *releases, merged=(), setting=True, status=0):
        nodes = [{"mergeCommit": {"oid": commit}} for commit in merged]
        self.run_script("find", {"contents": {"content": encoded(draft=setting)}, "releases?": list(releases),
                                 "graphql": {"data": {"repository": {"pullRequests": {"nodes": nodes}}}}}, status=status)
        return (self.folder / "output").read_text().splitlines()[-1] if not status else None

    def test_a_release_stays_unfinished_until_it_is_public(self):
        self.assertEqual(self.find(), "commit=")
        self.assertEqual(self.find(merged=["merge"]), "commit=merge")
        self.assertEqual(self.find(draft(1)), "commit=merge")
        self.assertEqual(self.find(draft(1) | {"draft": False}, draft(2, commit="main", login="someone")), "commit=")
        # Without the setting, Release Please would publish before the files are there.
        self.find(setting=None, status=1)

    def test_a_repeated_attempt_publishes_each_release_once_with_its_files(self):
        other = [draft(8, "v9.0.0", login="someone"), draft(9, "v1.0.0", "older")]
        self.run_script("publish", {"contents": {"content": encoded(draft=True)}, "fault": True,
                                    "releases?": [draft(1), draft(2), draft(3, "tool-v2.0.0"), *other]}, status=1)
        self.assertTrue(all(release["draft"] for release in json.loads(self.state.read_text())["releases?"]))
        for _ in range(2):
            self.run_script("publish")
            *published, first, second = sorted(json.loads(self.state.read_text())["releases?"], key=lambda release: release["id"])
            self.assertEqual([(release["tag_name"], release["draft"], release["assets"]) for release in published],
                             [(tag, False, ["a file.tar.gz"]) for tag in ("v1.1.0", "tool-v2.0.0")])
            self.assertEqual([first, second], other)
            self.assertEqual({release["body"] for release in published}, {"From the pull request"})

    def test_notes_list_a_pull_request_merged_seconds_before_the_release(self):
        lines = [f"* {title} in https://example.org/o/project/pull/{number}" for title, number in (("feat: A", 17), ("fix: B", 8), ("release", 7))]
        self.run_script("publish", {"contents": {"content": encoded(**{"changelog-type": "github"})}, "releases?": [draft(1)],
                                    "pulls": [{"number": 7}], "generate-notes": {"body": "\n".join(lines)}})
        release, = json.loads(self.state.read_text())["releases?"]
        self.assertEqual((release["draft"], release["body"].splitlines()), (False, lines[:2]))

    def test_only_the_job_without_code_of_the_project_can_write(self):
        jobs = load(GITHUB / "workflows/release.yml")["jobs"]
        self.assertEqual(jobs["check"]["permissions"], {"contents": "read"})
        for name in ("pull-request", "publish"):
            checkouts = [step["with"]["path"] for step in jobs[name]["steps"] if "checkout" in step["uses"]]
            self.assertEqual(checkouts, [".shared/gh-workflows"])


if __name__ == "__main__":
    unittest.main()
