"""Run the vulnerability scan with recorded answers from mise."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

AUDIT = Path(__file__).with_name("audit.py")
EMPTY = {"vulnerabilities": [], "unchecked": []}


class Audit(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "project"
        self.answers = Path(temp.name) / "answers"
        self.answers.mkdir()
        mise = Path(temp.name) / "bin/mise"
        mise.parent.mkdir()
        # The scan asks for the tools in mise.toml, for the other dependencies, and for single updates.
        mise.write_text(f"""#!/bin/sh
cd '{self.answers}'
shift 3
case "$#:$1" in 0:*) name=tools ;; 1:*@latest) name=latest ;; *) name=others; echo "$@" > arguments ;; esac
cat $name
cat $name.errors >&2 2>/dev/null
exit "$(cat $name.status)"
""")
        mise.chmod(0o755)
        self.env = {**os.environ, "PATH": f"{mise.parent}:{os.environ['PATH']}"}
        self.write(".github/workflows/checks.yml", "jobs:\n  checks:\n    steps:\n      - uses: actions/checkout@v7.0.1\n")
        self.write(".github/actions/setup/action.yml", "runs:\n  steps:\n    - uses: ./.github/actions/other\n"
                   f"    - uses: actions/cache/restore@{'a' * 40} # v6.1.0\n    - run: echo\n")
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(["git", "add", "."], cwd=self.root, check=True)
        for name in ("tools", "others", "latest"):
            self.answer(name)

    def write(self, name, text):
        (self.root / name).parent.mkdir(parents=True, exist_ok=True)
        (self.root / name).write_text(text)

    def answer(self, name, report=EMPTY, status=0, errors=""):
        (self.answers / name).write_text(report if isinstance(report, str) else json.dumps(report))
        (self.answers / f"{name}.status").write_text(str(status))
        (self.answers / f"{name}.errors").write_text(errors)

    def audit(self, status):
        result = subprocess.run(["python3", "-B", AUDIT], cwd=self.root, env=self.env, text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def finding(self, id="CVE-1"):
        return {"vulnerabilities": [{"tool": "yq", "version": "4.0.0", "id": id, "summary": "Code injection",
                                     "url": "https://osv.dev/"}], "unchecked": []}

    def test_scan_covers_actions(self):
        self.assertEqual(self.audit(0), "")
        self.assertEqual((self.answers / "arguments").read_text().split(), [
            "github:actions/cache@v6.1.0", "github:actions/checkout@v7.0.1",
        ])

    def test_an_available_update_blocks(self):
        for name in ("tools", "others"):
            with self.subTest(source=name):
                self.answer("tools")
                self.answer(name, self.finding(), 1)
                self.assertIn("yq 4.0.0: Code injection (https://osv.dev/). Update it.", self.audit(1))
        self.answer("latest", self.finding("CVE-2"), 1)
        self.assertIn("Update it", self.audit(1))

    def test_a_finding_without_an_update_stays_in_the_report(self):
        self.answer("tools", self.finding(), 1)
        self.answer("latest", self.finding(), 1)
        self.assertIn("The latest release has it too", self.audit(0))

    def test_unknown_latest_release_blocks(self):
        self.answer("tools", self.finding(), 1)
        self.answer("latest", EMPTY, 1, "mise ERROR not checked, the version did not resolve")
        self.assertIn("Update it", self.audit(1))

    def test_incomplete_reports_fail(self):
        for report, status, errors in (
            ("", 1, "mise ERROR request failed"), (EMPTY, 1, "the version did not resolve"),
            (self.finding(), 1, "mise ERROR not checked"), ("", 0, ""),
        ):
            with self.subTest(errors=errors):
                self.answer("others", report, status, errors)
                self.assertIn("gave no complete report", self.audit(1))

    def test_commit_hash_needs_its_release(self):
        self.write(".github/actions/setup/action.yml", f"runs:\n  steps:\n    - uses: actions/cache@{'a' * 40}\n")
        self.assertIn("add the release tag as a comment", self.audit(1))

    def test_dependency_without_an_advisory_source_stays_in_the_report(self):
        self.answer("tools", {"vulnerabilities": [], "unchecked": [{"tool": "toon", "version": "1.0.0"}]})
        self.assertIn("toon 1.0.0: no advisory source covers it.", self.audit(0))
