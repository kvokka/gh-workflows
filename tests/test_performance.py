"""Exercise the monitor against recorded shapes of GitHub API responses."""

import json
import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
for path in ("checks", ".github/lib", ".github/actions/performance"):
    sys.path.insert(0, str(ROOT / path))

import performance
from github_double import GitHub

ACTION = ROOT / ".github/actions/performance/action.yml"
LIMITS = dict(history=5, increasePercent=10, increaseSeconds=15, maxSeconds=600)


def step(name, seconds):
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return dict(name=name, started_at=start.isoformat(),
                completed_at=(start + timedelta(seconds=seconds)).isoformat(),
                conclusion="success")


def jobs(seconds):
    return [{"name": "tests", "steps": [
        step("Install", 900), step("Test", seconds), step("Upload", 700),
        {"name": "Optional", "conclusion": "skipped"},
    ]}]


TARGETS = {
    "tests.yml": {"events": ["pull_request"], "steps": ["Test", "Optional"]},
    "review.yml": {"events": ["pull_request_target"], "steps": ["Test"]},
}
PR = dict(number=17, created_at="2026-01-02T00:00:00Z", state="open",
          head={"sha": "abcdef123", "ref": "topic", "repo": {"id": 1}})


def run(number, **changes):
    return dict(id=number, run_number=number, html_url=f"https://example.org/runs/{number}",
                path=".github/workflows/tests.yml", event="pull_request", workflow_id=42,
                run_attempt=1, head_sha="abcdef123", conclusion="success",
                pull_requests=[{"number": 17}], head_repository={"id": 1}, head_branch="topic",
                created_at="2026-01-03T00:00:00Z", run_started_at="2026-01-03T00:00:01Z",
                updated_at="2026-01-03T00:10:00Z") | changes


def earlier(number, **changes):
    """Return a run that finished before the pull request opened."""
    return run(number, head_sha="old", pull_requests=[], created_at="2026-01-01T00:00:00Z",
               updated_at="2026-01-01T12:00:00Z") | changes


class Performance(unittest.TestCase):
    def setUp(self):
        self.github = GitHub(self, pulls={"17": PR})

    def test_thresholds(self):
        self.assertIsNone(performance.alert(115, [100, 101], LIMITS))
        self.assertIsNone(performance.alert(215, [200], LIMITS))
        self.assertIn("🟠", performance.alert(115, [100], LIMITS)[0])
        self.assertIsNone(performance.alert(600, [800], LIMITS))
        self.assertIsNone(performance.alert(0, [0], LIMITS))
        self.assertIsNone(performance.alert(14, [0], LIMITS))
        self.assertIn("zero", performance.alert(15, [0], LIMITS)[2])
        self.assertIn("🔴", performance.alert(601, [600], LIMITS)[0])
        self.assertIn("🔵", performance.alert(0, [], LIMITS)[0])
        custom = dict(history=1, increasePercent=20, increaseSeconds=5, maxSeconds=120)
        self.assertIn("🟠", performance.alert(25, [20], custom)[0])
        self.assertIsNone(performance.alert(119, [100], custom))
        self.assertIn("🟠", performance.alert(120, [100], custom)[0])
        self.assertIn("🔴", performance.alert(121, [200], custom)[0])

    def test_five_slow_runs_update_one_comment_then_recovery_removes_it(self):
        # Each of these would raise the mean if the report counted it.
        others = [earlier(20, event="push"), earlier(21, conclusion="failure"), earlier(22, workflow_id=43)]
        runs = [*others, *map(earlier, range(1, 6))]
        timings = dict.fromkeys(range(1, 6), 60) | dict.fromkeys(range(6, 11), 120) | {11: 74}
        timings |= dict.fromkeys((20, 21, 22), 999)
        self.github.serve(jobs={f"{number}/1": jobs(seconds) for number, seconds in timings.items()})
        writes = []

        def monitor(event):
            self.github.serve(runs=runs)
            performance.monitor(event, TARGETS, LIMITS)
            writes.extend(self.github.writes())
            return self.github.bodies()

        for number in range(6, 11):
            runs.append(run(number))
            body, = monitor({"workflow_run": runs[-1]})
            self.assertIn(f"/runs/{number}/attempts/1", body)
            self.assertEqual(body.count("**120s** | 60s | +100.0%"), 1)
        queries = [parse_qs(urlsplit(call).query) for call in self.github.calls() if "/workflows/42/runs" in call]
        self.assertEqual([query["created"] for query in queries], [["<" + PR["created_at"]]])
        # A delayed completion and a manual refresh leave the same result.
        monitor({"workflow_run": run(6)})
        monitor({"inputs": {"pull_request": "17"}})
        runs.append(run(11))
        self.assertEqual(monitor({"workflow_run": runs[-1]}), [])
        create, change = "POST issues/17/comments", "PATCH issues/comments/1"
        self.assertEqual(writes, [create, *[change] * 4, "DELETE issues/comments/1"])

    def test_missing_link_and_multiple_workflows_on_current_head(self):
        review = dict(path=".github/workflows/review.yml", event="pull_request_target", workflow_id=43)
        current = run(6, pull_requests=[], run_attempt=2, **review)
        other = PR | {"number": 18, "head": PR["head"] | {"repo": {"id": 2}}}
        times = [90, 110, 100, 100, 100]
        self.github.serve(
            pulls={"18": other, "17": PR},
            runs=[current, run(7), run(8, head_branch="other"), run(9, event="push"),
                  run(10, pull_requests=[{"number": 18}]), run(11, head_sha="old"),
                  run(12, created_at="2025-01-01T00:00:00Z"), run(13, head_repository={"id": 2}),
                  earlier(30, **review), *(earlier(25 - n) for n in range(5))],
            jobs={"6/2": jobs(165), "30/1": jobs(150), "7/1": jobs(120)}
            | {f"{25 - n}/1": jobs(seconds) for n, seconds in enumerate(times)},
        )
        performance.monitor({"workflow_run": current}, TARGETS, LIMITS)
        self.assertEqual(self.github.calls()[0], "GET commits/abcdef123/pulls?per_page=100")
        self.assertEqual(self.github.writes(), ["POST issues/17/comments"])
        body, = self.github.bodies()
        self.assertTrue(body.startswith(performance.SIGNATURE))
        self.assertIn("/runs/6/attempts/2", body)
        self.assertIn("/runs/7/attempts/1", body)
        self.assertIn("Increase of at least 10% and 15s", body)
        self.assertIn("**165s** | 150s | +10.0%", body)
        self.assertIn("**120s** | 100s | +20.0% | 90s, 110s, 100s, 100s, 100s", body)
        self.assertNotIn("Install", body)
        self.assertNotIn("Upload", body)

    def test_no_guess_for_ambiguous_pr(self):
        self.github.serve(pulls={"17": PR, "18": PR | {"number": 18}})
        with self.assertRaisesRegex(ValueError, "unique pull request"):
            performance.monitor({"workflow_run": run(6, pull_requests=[])}, TARGETS, LIMITS)
        self.assertEqual(len(self.github.calls()), 1)

    def test_history_excludes_late_finishes_and_fills_window(self):
        late = [earlier(number, created_at="2026-01-01T06:00:00Z", updated_at=PR["created_at"]) for number in range(100, 200)]
        self.github.serve(runs=[*late, earlier(1), earlier(2)])
        result = list(performance.previous_runs(run(6), PR["created_at"], 1))
        self.assertEqual(result, [earlier(2)])
        self.assertIn("&page=2", self.github.calls()[-1])

    def test_new_step_and_changed_job(self):
        sample = jobs(30)
        sample[0]["name"] = "tests |`\n# text"
        sample[0]["steps"].append(step("Build", 701))
        self.github.serve(runs=[earlier(1)], jobs={"2/1": sample, "1/1": jobs(30)})
        rows = list(performance.rows(run(2), PR["created_at"], ["Build", "Test"], LIMITS))
        self.assertEqual(len(rows), 2)
        self.assertIn("No history", rows[0])
        self.assertIn("🔴 Slow", rows[1])
        self.assertNotIn("\n", rows[0])
        self.assertEqual(rows[0].count("|"), 8)

    def test_ignore_pushes_failed_runs_closed_pr_and_obsolete_heads(self):
        for change in [dict(event="push"), dict(event="schedule"), dict(conclusion="failure")]:
            performance.monitor({"workflow_run": run(6, **change)}, TARGETS, LIMITS)
        self.assertEqual(self.github.calls(), [])
        for pulls, change in [
            ({"17": PR | {"state": "closed"}}, {}), ({"17": PR}, dict(head_sha="old")), ({}, dict(pull_requests=[])),
        ]:
            with self.subTest(change=change):
                self.github.serve(pulls=pulls)
                performance.monitor({"workflow_run": run(6, **change)}, TARGETS, LIMITS)
                self.assertEqual(len(self.github.calls()), 1)

    def test_skipped_or_untracked_steps(self):
        self.github.serve(runs=[run(6, path=".github/workflows/other.yml"), run(7)], jobs={"7/1": []})
        self.assertIsNone(performance.report(PR, TARGETS, LIMITS))
        self.assertEqual(len(self.github.calls()), 2)

    def test_inputs_set_the_thresholds(self):
        inputs = json.loads(subprocess.check_output(["yq", "-o=json", ".inputs", ACTION]))
        env = {name.upper().replace("-", "_"): entry.get("default") for name, entry in inputs.items()}
        self.assertEqual(performance.thresholds(env), LIMITS)
        for value in ("0", "-1", "1.5", ""):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "increase-percent must be a positive"):
                performance.thresholds(env | {"INCREASE_PERCENT": value})
