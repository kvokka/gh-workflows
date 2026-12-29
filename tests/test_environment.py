"""Exercise the environment report."""

import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from github_double import GitHub

GITHUB = Path(__file__).resolve().parents[1] / ".github"
sys.path.insert(0, str(GITHUB / "lib"))
sys.path.insert(0, str(GITHUB / "actions/environment"))
sys.path.insert(0, str(GITHUB.parent / "checks"))
import environment
import pull_request

REPO = "https://example.org"
PR = f"{REPO}/pull/3"
CATALOG = "standards/environment.toml"
STANDARDS = """[CI_BUDGET_SECONDS]
default = 300
description = "Seconds for the full command."

[TEST_BUDGET_SECONDS]
default = 20
description = "Seconds for one test."
"""


class EnvironmentReport(unittest.TestCase):
    def setUp(self):
        self.github = GitHub(self)
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.shared = Path(workspace.name) / "shared.toml"
        self.shared.write_text(STANDARDS)
        change = patch.dict(os.environ, GITHUB_WORKSPACE=workspace.name, STANDARDS="shared.toml")
        change.start()
        self.addCleanup(change.stop)

    def serve(self, before, after, path="mise.toml", **state):
        trees = {sha: {} if text is None else {path: text} for sha, text in (("base", before), ("head", after))}
        self.github.serve(trees=trees, **state)

    def render(self, before, after, path="mise.toml"):
        status = (
            "added" if before is None else "removed" if after is None else "modified"
        )
        files = [{"filename": path, "status": status}]
        self.serve(before, after, path)
        return environment.report(files, "base", "head", PR)

    def test_standard_and_custom_names(self):
        ci, test = 300, 20
        body = self.render(
            '[env]\nCI_BUDGET_SECONDS = "400"\nOLD = "private"\n',
            f'[env]\nCI_BUDGET_SECONDS = "450"\nTEST_BUDGET_SECONDS = "{test}"\nNEW = "private"\n',
        )
        self.assertIn(
            f"| [`CI_BUDGET_SECONDS`]({REPO}/blob/head/mise.toml#L2) "
            f"| Changed | Yes | `{ci}` | `400` | `450` |",
            body,
        )
        self.assertIn(
            f"| [`TEST_BUDGET_SECONDS`]({REPO}/blob/head/mise.toml#L3) "
            f"| Added | Yes | `{test}` | — | `{test}` |",
            body,
        )
        self.assertIn(
            f"[`NEW`]({REPO}/blob/head/mise.toml#L4) | Added | No | — | — | Hidden |",
            body,
        )
        self.assertIn(
            f"[`OLD`]({REPO}/blob/base/mise.toml#L3) | Removed | No | — | Hidden | — |",
            body,
        )
        self.assertNotIn("private", body)

    def test_no_noise(self):
        before = '[env]\nFOO = "test"\n[tools]\npython = "3.12"'
        after = (
            '[[env]]\n_.file = "local"\nFOO = "test" # note\n[tools]\npython = "3.13"'
        )
        self.assertIsNone(self.render(before, after))
        self.assertIsNone(self.render(None, "invalid", "other.toml"))
        self.assertIsNone(self.render(None, "[tools]"))

    def test_project_defaults_and_assignments(self):
        body = self.render(
            '[env]\nCI_BUDGET_SECONDS = "90"\nSOURCE = "private"\n',
            '[env]\nCI_BUDGET_SECONDS = { default = "90" }\n'
            'SOURCE = { default = "private" }\n'
            'TEST_BUDGET_SECONDS = { default = "{{ env.SECRET }}" }\n'
            'TOKEN = { default = "123456" }\n',
        )
        self.assertIn("| `90` | Default `90` |", body)
        self.assertIn("| Hidden | Default (hidden) |", body)
        self.assertNotIn("private", body)
        self.assertNotIn("SECRET", body)
        self.assertNotIn("123456", body)

    def test_catalog(self):
        old = '[LIMIT]\ndefault = 42\ndescription = "Seconds"\n'
        new = old.replace("42", "45") + '[TRIES]\ndefault = 3\ndescription = "Attempts"'
        body = self.render(old, new, environment.CATALOG)
        self.assertIn("### Standard variables", body)
        self.assertIn(
            f"[`LIMIT`]({REPO}/blob/head/{environment.CATALOG}#L1) | Changed | `42` | `45` |",
            body,
        )
        self.assertIn(
            f"[`TRIES`]({REPO}/blob/head/{environment.CATALOG}#L4) | Added | — | `3` |",
            body,
        )
        self.assertIsNone(
            self.render(old, old.replace("Seconds", "Time"), environment.CATALOG)
        )
        with self.assertRaises(ValueError):
            self.render(None, "[INVALID]\ndefault = 1", environment.CATALOG)

    def test_project_extends_the_shared_catalog(self):
        own = '[RETRIES]\ndefault = 3\ndescription = "Attempts"\n[TEST_BUDGET_SECONDS]\ndefault = 60\ndescription = "Seconds"\n'
        text = "[env]\nCI_BUDGET_SECONDS = 400\nRETRIES = 5\nTEST_BUDGET_SECONDS = 30\n"
        files = [{"filename": "mise.toml", "status": "added"}]
        for shared, ci in (("shared.toml", "Yes | `300` | — | `400`"), ("", "No | — | — | Hidden")):
            with self.subTest(shared=shared), patch.dict(os.environ, STANDARDS=shared):
                self.github.serve(trees={"base": {}, "head": {"mise.toml": text, CATALOG: own}})
                body = environment.report(files, "base", "head", PR)
                self.assertRegex(body, rf"CI_BUDGET_SECONDS.* \| Added \| {re.escape(ci)} \|")
                self.assertRegex(body, r"RETRIES.* \| Added \| Yes \| `3` \| — \| `5` \|")
                self.assertRegex(body, r"TEST_BUDGET_SECONDS.* \| Added \| Yes \| `60` \| — \| `30` \|")

    def test_invalid_project_catalog(self):
        self.github.serve(trees={"base": {}, "head": {CATALOG: "[broken"}})
        with self.assertRaisesRegex(ValueError, "Invalid TOML in 'standards/environment.toml' at head"):
            environment.report([], "base", "head", PR)

    def test_table_default_is_data_and_project_paths_stay_private(self):
        catalog = '[ROOT]\ndefault = { inside = "OTHER" }\ndescription = "Directory"'
        body = self.render(None, catalog, environment.CATALOG)
        self.assertIn('| Added | — | `{"inside": "OTHER"}` |', body)
        body = self.render(None, '[env]\nROOT = "private"')
        self.assertIn("| Added | No | — | — | Hidden |", body)
        self.assertNotIn("private", body)

    def test_string_defaults(self):
        old = '[ROOT]\ndefault = "old path"\ndescription = "Directory"'
        new = '# Paths\n[ROOT]\ndefault = ""\ndescription = "Directory"'
        added = self.render(None, new, environment.CATALOG)
        self.assertIn('| Added | — | `""` |', added)
        body = self.render(old, new, environment.CATALOG)
        self.assertIn(
            f'[`ROOT`]({REPO}/blob/head/{environment.CATALOG}#L2) | Changed | `"old path"` | `""` |',
            body,
        )
        self.assertNotIn(f"{PR}/files", body)
        removed = self.render(old, None, environment.CATALOG)
        self.assertIn(f"({REPO}/blob/base/{environment.CATALOG}#L1)", removed)
        self.assertIn('| Removed | `"old path"` | — |', removed)
        self.shared.write_text(new)
        body = self.render(None, '[env]\nROOT = "private"')
        self.assertIn('| Added | Yes | `""` | — | Hidden |', body)
        self.assertNotIn("private", body)

    def test_last_environment_declaration_and_file_fallback(self):
        text = '[[env]]\nNAME = "one"\n[[ env ]]\n"NAME" = "two"\n[tools]\nNAME = "three"'
        body = self.render(None, text, "my app/#1/mise.toml")
        self.assertIn(f"[`NAME`]({REPO}/blob/head/my%20app/%231/mise.toml#L4)", body)
        body = self.render(None, 'env = { NAME = "one" }')
        self.assertIn(f"[`NAME`]({REPO}/blob/head/mise.toml)", body)
        body = self.render(None, '[env]\nNAME = """one\nNAME = two\n"""')
        self.assertIn(f"[`NAME`]({REPO}/blob/head/mise.toml)", body)

    def test_untrusted_input(self):
        body = self.render(
            None,
            '[env]\nCI_BUDGET_SECONDS = "{{env.SECRET}}"\n"X|`" = "hidden value"\n',
            "app|\n# heading/mise.toml",
        )
        self.assertNotIn("SECRET", body)
        self.assertNotIn("hidden value", body)
        self.assertNotIn("\n# heading", body)
        self.assertIn("`X¦′`", body)
        self.assertIn("app%7C%0A%23%20heading/mise.toml", body)
        body = self.render(
            None,
            '[TEXT]\ndefault = "one|`\\n# heading"\ndescription = "Text"',
            environment.CATALOG,
        )
        self.assertNotIn("\n# heading", body)
        self.assertIn(r"one\|", body)
        self.assertNotIn("|`", body)
        with self.assertRaisesRegex(ValueError, "Invalid TOML"):
            self.render(None, "[env\ninvalid")

    def test_file_rename(self):
        files = [
            {
                "filename": "app/mise.toml",
                "previous_filename": "mise.toml",
                "status": "renamed",
            }
        ]
        text = '[env]\nFOO = "private"'
        self.github.serve(trees={"base": {"mise.toml": text}, "head": {"app/mise.toml": text}})
        body = environment.report(files, "base", "head", PR)
        self.assertIn("### `app/mise.toml`", body)
        self.assertIn("### `mise.toml`", body)
        self.assertIn("Added", body)
        self.assertIn("Removed", body)
        self.assertIn(f"({REPO}/blob/head/app/mise.toml#L2)", body)
        self.assertIn(f"({REPO}/blob/base/mise.toml#L2)", body)

    def test_comment_and_revert(self):
        pr = {
            "number": 3,
            "head": {"sha": "head"},
            "base": {"sha": "old"},
            "html_url": PR,
        }
        changed = [{"filename": "mise.toml", "status": "modified"}]
        self.serve("", '[env]\nTOKEN = "private"', pulls={"3": pr}, files={"3": changed}, mergeBases={"old...head": "base"})
        with tempfile.TemporaryDirectory() as directory:
            event = Path(directory) / "event.json"
            event.write_text(json.dumps({"pull_request": pr | {"user": {"login": "someone"}, "head": {"sha": "head", "repo": {"full_name": "o/project"}}}}))
            with patch.dict(os.environ, GITHUB_EVENT_PATH=str(event)):
                pull_request.update(environment.SIGNATURE, environment.render)
                self.assertIn("GET contents/mise.toml?ref=base", self.github.calls())
                self.assertEqual(self.github.writes(), ["POST issues/3/comments"])
                body, = self.github.bodies()
                self.assertTrue(body.startswith(f"{environment.SIGNATURE}\n## Environment variables for `head`\n"))
                self.assertIn(f"[`TOKEN`]({REPO}/blob/head/mise.toml#L2)", body)
                self.assertNotIn("private", body)
                self.github.serve(files={"3": []})
                pull_request.update(environment.SIGNATURE, environment.render)
                self.assertEqual(self.github.writes(), ["DELETE issues/comments/1"])
                self.assertEqual(self.github.bodies(), [])
