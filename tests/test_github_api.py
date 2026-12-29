"""Run the GitHub client against a gh double that fails on demand."""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

for path in (".github/lib", "checks"):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / path))
import github_api
import pull_request
from github_double import GitHub, comment
from markdown_code import LIMIT, code_span

PULL = {"number": 3, "head": {"sha": "head"}}


class Clock:
    """Advance by the requested delay without waiting."""

    def __init__(self):
        self.now = 0
        self.delays = []

    def sleep(self, seconds):
        self.delays.append(seconds)
        self.now += seconds


class GitHubClient(unittest.TestCase):
    def setUp(self):
        self.github = GitHub(self, pulls={"3": PULL})
        self.clock = Clock()
        clock = patch.object(github_api, "time", SimpleNamespace(sleep=self.clock.sleep, monotonic=lambda: self.clock.now))
        clock.start()
        self.addCleanup(clock.stop)

    def prepare(self, *comments, **faults):
        self.github.serve(faults=faults, comments=[comment(n, body) for n, body in enumerate(comments, 1)])

    def test_read_recovers_from_transient_faults(self):
        for fault in (
            "gh: Bad Gateway (HTTP 502)", "gh: HTTP 503", "gh: Slow down (HTTP 429)",
            "gh: Timeout (HTTP 408)", "gh: HTTP 403",
            "error connecting to api.github.com\ncheck your internet connection or https://githubstatus.com",
            'Get "https://example.org/x": unexpected EOF',
        ):
            with self.subTest(fault=fault):
                self.prepare(GET=[fault, fault])
                self.clock.delays.clear()
                self.assertEqual(github_api.api("pulls/3"), PULL)
                self.assertEqual(self.clock.delays, [1, 2])

    def test_read_gives_up_and_names_the_operation(self):
        self.prepare(GET=["gh: Bad Gateway (HTTP 502)"] * 100)
        with self.assertRaisesRegex(RuntimeError, r"GET pulls/3 failed after 7 attempts: .*HTTP 502"):
            github_api.api("pulls/3")
        self.assertLess(self.clock.now, github_api.RETRY_SECONDS)

    def test_definite_refusal_fails_at_once(self):
        for fault in ("gh: Forbidden (HTTP 403)", "gh: Not Found (HTTP 404)",
                      "gh: To use GitHub CLI in a GitHub Actions workflow, set the GH_TOKEN"):
            with self.subTest(fault=fault):
                self.prepare(GET=[fault])
                with self.assertRaisesRegex(RuntimeError, "GET pulls/3 failed"):
                    github_api.api("pulls/3")
                self.assertEqual(self.github.calls(), ["GET pulls/3"])
        self.assertIsNone(github_api.api("contents/missing.md?ref=head", raw=True))

    def test_hanging_read_ends(self):
        self.prepare(GET=["hang"])
        with patch.object(github_api, "CALL_SECONDS", 0.5):
            self.assertEqual(github_api.api("pulls/3"), PULL)
        self.assertEqual(self.github.calls(), ["GET pulls/3"] * 2)

    def publish(self, body):
        pull_request.publish(3, "head", "<!-- report -->", body)
        return self.github.bodies(), self.github.writes()

    def test_unanswered_write_leaves_one_current_comment(self):
        old, new = "<!-- report --> old", "<!-- report --> new"
        for before, after, method in (([], new, "POST"), ([old], new, "PATCH"), ([old], None, "DELETE")):
            # A lost request needs another write. A lost answer doesn't.
            for fault, count in (("gh: HTTP 502", 2), ("lost", 1)):
                with self.subTest(method=method, fault=fault):
                    self.prepare(*before, **{method: [fault]})
                    comments, writes = self.publish(after)
                    self.assertEqual(comments, [after] if after else [])
                    self.assertEqual(len(writes), count, writes)

    def test_late_write_leaves_no_second_comment(self):
        for body in ("<!-- report --> new", None):
            with self.subTest(body=body):
                self.prepare("<!-- report --> a", "unrelated", "<!-- report --> a")
                comments, _ = self.publish(body)
                self.assertEqual(comments, [body, "unrelated"] if body else ["unrelated"])

    def test_refused_write_is_not_repeated(self):
        self.github.serve(permissions={"pull-requests": "read"})
        with self.assertRaisesRegex(RuntimeError, "POST issues/3/comments failed: .*HTTP 403"):
            self.publish("<!-- report --> new")
        self.assertEqual(self.github.writes(), ["POST issues/3/comments"])

    def test_pages(self):
        jobs = [{"name": f"job {number}"} for number in range(3)]
        files = [{"filename": f"{number}.md"} for number in range(3)]
        self.github.serve(jobs={"1/1": jobs}, files={"3": files})
        endpoint = "actions/runs/1/attempts/1/jobs?per_page=2"
        self.assertEqual(github_api.api(endpoint, pages="jobs"), jobs)
        self.assertEqual(github_api.api("pulls/3/files?per_page=2", pages=True), files)
        self.assertEqual(github_api.api(endpoint)["jobs"], jobs[:2])


class CodeSpan(unittest.TestCase):
    def test_untrusted_text_stays_inside_one_cell(self):
        text = code_span("a`](bad) | b\\\n# c\t<!-- d")
        self.assertEqual(text, "`a′](bad) ¦ b＼ # c <!-- d`")
        long = code_span("x" * 5000)
        self.assertLessEqual(len(long), LIMIT + 2)
        self.assertTrue(long.endswith("…`"))


if __name__ == "__main__":
    unittest.main()
