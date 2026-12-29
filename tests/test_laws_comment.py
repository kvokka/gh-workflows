"""Run the comment of the pull request as the action does, against a local server and a double of the gh program."""

import json
import os
import subprocess

from github_double import GitHub
from laws_project import CONFIG, ROOT, TWO_FOLDERS, LawsProject, law

ACTION = ROOT / ".github/actions/laws"
CLEAN = {"commit": "", "findings": [], "uncovered": [], "failures": [], "lockfiles": [], "unscanned": [], "counts": {"tools": 2, "actions": 1}}
FINDING = {"kind": "tool", "name": "yq", "version": "4.1.0", "where": "mise.toml", "id": "CVE-2026-1", "summary": "Reads a file",
           "severity": "high", "update": True, "fixed": ""}
LINE = "No known vulnerabilities in 2 tools and 1 action."


class LawsComment(LawsProject):
    def setUp(self):
        super().setUp()
        self.github = GitHub(self)
        self.git("config", "uploadpack.allowAnySHA1InWant", "true")
        # The action asks the server for the commits. Git finds the repository of the test at that address.
        (self.home / "server.gitconfig").write_text(f'[url "file://{self.root}"]\ninsteadOf = https://example.org/o/project\n')

    def publish(self, status=0, source="o/project", author="someone", scan=None, **env):
        scan = json.dumps(CLEAN) if scan is None else scan
        step = json.loads(subprocess.check_output(["yq", "-o=json", ".runs.steps[-1]", ACTION / "action.yml"]))
        values = {"github.action_path": str(ACTION), "github.token": "synthetic", "inputs.vulnerabilities": scan}
        for key, text in step["env"].items():
            for expression, value in values.items():
                text = text.replace(f"${{{{ {expression} }}}}", value)
            env.setdefault(key, text)
        event = self.home / "event.json"
        event.write_text(json.dumps({"pull_request": {
            "number": 3, "user": {"login": author}, "head": {"repo": source and {"full_name": source}}}}))
        result = subprocess.run(
            ["python3", "-B", ACTION / "comment.py"], cwd=self.home, text=True, capture_output=True, timeout=15,
            env={**self.env, "PATH": os.environ["PATH"], "GITHUB_SERVER_URL": "https://example.org", "GITHUB_REPOSITORY": "o/project",
                 "GITHUB_EVENT_PATH": str(event), "GITHUB_STEP_SUMMARY": str(self.home / "summary"),
                 "GIT_CONFIG_GLOBAL": str(self.home / "server.gitconfig"), **env})
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        self.assertNotIn("synthetic", result.stdout + result.stderr)
        return result.stderr

    def pull(self, base, head):
        self.github.serve(pulls={"3": {"number": 3, "head": {"sha": head}, "base": {"sha": base}, "html_url": "url"}},
                          mergeBases={f"{base}...{head}": base})

    def test_comment_has_the_content_of_the_local_command(self):
        before = {"engineering/laws/a.md": law("Close the gate.", "house"), "docs/a.md": "# A"}
        for name, extra in {"one folder": {}, "two folders": {CONFIG: TWO_FOLDERS, "laws/b.md": law("Water it.", "house", "shared")},
                            "presets": {"engineering/presets.toml": '[guard]\nrequired = ["house"]\n'}}.items():
            with self.subTest(repository=name):
                base = self.commit(before | extra)
                head = self.commit({key: text.replace("gate", "door").replace("Water", "Feed") for key, text in (before | extra).items()} | {"docs/b.md": "# B"})
                self.github.serve(comments=[])
                self.pull(base, head)
                self.publish()
                comment, = self.github.bodies()
                local = self.run_report("--base", base)
                self.assertIn("### Law sizes", local)
                self.assertEqual(comment, f"<!-- gh-workflows:laws -->\n{local}\n{LINE}")

    def test_vulnerabilities_join_the_comment_and_the_job_passes(self):
        base, head = self.commit({"app.py": "old"}), self.commit({"app.py": "new"})
        self.pull(base, head)
        # A clean scan alone needs no comment.
        self.publish()
        self.assertEqual(self.github.bodies(), [])
        for name, scan, text in (
            ("finding", json.dumps(CLEAN | {"findings": [FINDING]}), "- `yq` `4.1.0` in `mise.toml`: [`CVE-2026-1`]"),
            ("incomplete", json.dumps(CLEAN | {"failures": ["mise audit failed: no network"]}), "- `mise audit failed: no network`"),
            ("no result", "", "The job vulnerabilities gave no result."), ("no data", "$(touch ran)", "The job vulnerabilities gave no result."),
        ):
            with self.subTest(scan=name):
                self.publish(scan=scan)
                comment, = self.github.bodies()
                self.assertTrue(comment.startswith("<!-- gh-workflows:laws -->\n## Known vulnerabilities\n"), comment)
                self.assertIn(text, comment)
        self.assertFalse((self.home / "ran").exists())
        self.pull(base, self.commit({"app.py": "new", "docs/a.md": "# A"}))
        self.publish(scan=json.dumps(CLEAN | {"findings": [FINDING]}))
        comment, = self.github.bodies()
        self.assertLess(comment.index("### Documentation"), comment.index("## Known vulnerabilities"))

    def test_run_that_cannot_comment_shows_the_report_in_its_summary(self):
        base, head = self.commit({"app.py": ""}), self.commit({"docs/a.md": "# A"})
        self.pull(base, head)
        # GitHub refuses these writes. The third repository no longer exists.
        self.github.serve(permissions={"contents": "read", "pull-requests": "read"})
        for source, author in (("fork/project", "someone"), ("o/project", "dependabot[bot]"), (None, "someone")):
            with self.subTest(source=source, author=author):
                (self.home / "summary").unlink(missing_ok=True)
                self.publish(source=source, author=author)
                self.assertEqual((self.home / "summary").read_text(), f"<!-- gh-workflows:laws -->\n{self.run_report('--base', base)}\n{LINE}\n")
                self.assertEqual(self.github.writes(), [])

    def test_comment_goes_when_nothing_is_left_to_report(self):
        base = self.commit({"app.py": "old"})
        head = self.commit({"app.py": "old", "docs/a.md": "# A"})
        self.pull(base, head)
        self.publish()
        self.assertEqual(len(self.github.bodies()), 1)
        self.pull(base, self.commit({"app.py": "new"}))
        self.publish()
        self.assertEqual(self.github.bodies(), [])

    def test_pull_request_is_data(self):
        """A pull request with every file that a tool would run by itself."""
        marker = self.home / "ran"
        run = f"touch {marker}"
        base = self.commit({"app.py": "old"})
        head = self.commit({
            "docs/a.md": "# A", "mise.toml": f'[env]\nX = "{{{{ exec(command=\'{run}\') }}}}"\n', "hk.pkl": "broken",
            "sitecustomize.py": f"import os; os.system({run!r})", "json.py": "raise SystemExit('wrong module')",
            ".gitattributes": "*.md filter=evil diff=evil\n", ".githooks/post-checkout": f"#!/bin/sh\n{run}\n",
        })
        self.pull(base, head)
        self.publish()
        self.assertIn("docs/a.md", self.github.bodies()[0])
        self.assertFalse(marker.exists())
        self.assertFalse((self.home / "docs").exists())

    def test_token_reaches_only_the_programs_that_need_it(self):
        base, head = self.commit({"app.py": ""}), self.commit({"docs/a.md": "---\ntitle: A\n---\n"})
        self.pull(base, head)
        folder = self.home / "bin"
        folder.mkdir()
        log = self.home / "seen"
        for name in ("git", "yq"):
            real = subprocess.check_output(["which", name], text=True).strip()
            (folder / name).write_text(f'#!/bin/sh\nenv | grep -qi -e synthetic -e AUTHORIZATION && echo "{name} $*" >> {log}\nexec {real} "$@"\n')
            (folder / name).chmod(0o755)
        self.publish(PATH=f"{folder}{os.pathsep}{os.environ['PATH']}", MISE_GITHUB_TOKEN="")
        seen = log.read_text().splitlines()
        self.assertEqual(len(seen), 1, seen)
        self.assertIn(" fetch ", seen[0])
        self.assertNotIn("synthetic", seen[0])

    def test_failed_fetch_leaves_the_comment(self):
        base = self.commit({"app.py": ""})
        self.pull(base, "f" * 40)
        self.assertIn("Fetching the pull request failed", self.publish(status=1))
        self.assertEqual(self.github.writes(), [])
