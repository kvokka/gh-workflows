"""Report current pull request timings against runs before the pull request opened."""

import json
import os
import re
from datetime import datetime
from pathlib import Path
from statistics import mean
from urllib.parse import urlencode

from github_api import api
from markdown_code import code_span
from pull_request import publish

SIGNATURE = "<!-- gh-workflows:performance -->"

# The thresholds and the inputs of the action that set them.
INPUTS = {"history": "history", "increasePercent": "increase-percent", "increaseSeconds": "increase-seconds", "maxSeconds": "max-seconds"}


def thresholds(env):
    result = {}
    for key, name in INPUTS.items():
        value = env[name.upper().replace("-", "_")]
        if not re.fullmatch("[0-9]+", value) or int(value) < 1:
            raise ValueError(f"The input {name} must be a positive integer")
        result[key] = int(value)
    return result


def matches_pr(run, pr):
    head = pr["head"]
    return (
        head["sha"] == run["head_sha"]
        and head["ref"] == run["head_branch"]
        and head["repo"] and run["head_repository"]
        and head["repo"]["id"] == run["head_repository"]["id"]
        and pr["created_at"] <= run["created_at"]
        and (not run["pull_requests"] or any(link["number"] == pr["number"] for link in run["pull_requests"]))
    )


def pull_request(run):
    linked = run["pull_requests"]
    if len(linked) == 1:
        return api(f"pulls/{linked[0]['number']}")

    # GitHub can omit the link for forks. Ignore obsolete heads.
    pulls = api(f"commits/{run['head_sha']}/pulls?per_page=100", pages=True)
    matches = [pr for pr in pulls if pr["state"] == "open" and matches_pr(run, pr)]
    if len(matches) > 1:
        raise ValueError(f"Cannot identify a unique pull request for run {run['id']}")
    return matches[0] if matches else None


def current_runs(pr, targets):
    endpoint = f"actions/runs?head_sha={pr['head']['sha']}&status=success&per_page=100"
    latest = {}
    for run in api(endpoint, pages="workflow_runs"):
        workflow = run["path"].removeprefix(".github/workflows/")
        if workflow not in targets or run["event"] not in targets[workflow]["events"]:
            continue
        if not matches_pr(run, pr):
            continue
        key = workflow, run["event"]
        if key not in latest or run["run_number"] > latest[key]["run_number"]:
            latest[key] = run
    return latest


def previous_runs(run, cutoff, count):
    endpoint = f"actions/workflows/{run['workflow_id']}/runs"
    query = urlencode(dict(event=run["event"], status="success", created=f"<{cutoff}", per_page=100))
    page = 1
    while count:
        batch = api(f"{endpoint}?{query}&page={page}")["workflow_runs"]
        for earlier in batch:
            # The creation filter alone admits attempts that finished after the cutoff.
            if earlier["updated_at"] < cutoff:
                yield earlier
                count -= 1
                if not count:
                    return
        if len(batch) < 100:
            return
        page += 1


def measurements(run, names):
    endpoint = f"actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs"
    jobs = api(f"{endpoint}?per_page=100", pages="jobs")
    times = {}
    for job in jobs:
        for step in job.get("steps", []):
            if step["name"] not in names or step["conclusion"] != "success":
                continue
            start = datetime.fromisoformat(step["started_at"].replace("Z", "+00:00"))
            end = datetime.fromisoformat(step["completed_at"].replace("Z", "+00:00"))
            key = job["name"], step["name"]
            if key in times or end < start:
                raise ValueError(f"Ambiguous step timing for run {run['id']}")
            times[key] = (end - start).total_seconds()
    return times


def alert(current, history, limits):
    slow = current > limits["maxSeconds"]
    if not history:
        return ("🔴 Slow" if slow else "🔵 New"), "—", "No history"
    average = mean(history)
    delta = current - average
    increased = delta >= limits["increaseSeconds"] and delta * 100 >= average * limits["increasePercent"]
    if not slow and not increased:
        return None
    change = f"{(current / average - 1):+.1%}" if average else "Up from zero"
    return ("🔴 Slow" if slow else "🟠 Increase"), f"{average:g}s", change


def rows(run, cutoff, names, limits):
    times = measurements(run, names)
    if not times:
        return
    earlier = [measurements(old, names) for old in previous_runs(run, cutoff, limits["history"])]
    attempt = run["run_attempt"]
    workflow = code_span(Path(run["path"]).name)
    link = f"[{workflow} #{run['run_number']}]({run['html_url']}/attempts/{attempt})"
    for key, seconds in times.items():
        history = [sample[key] for sample in earlier if key in sample]
        result = alert(seconds, history, limits)
        if result is None:
            continue
        status, average, change = result
        job, step = key
        values = ", ".join(f"{value:g}s" for value in history) or "—"
        yield f"| {status} | {link} | {code_span(job)} / {code_span(step)} | **{seconds:g}s** | {average} | {change} | {values} |"


def report(pr, targets, limits):
    alerts = [
        row
        for (workflow, event), run in sorted(current_runs(pr, targets).items())
        for row in rows(run, pr["created_at"], targets[workflow]["steps"], limits)
    ]
    if not alerts:
        return None
    return "\n".join([
        SIGNATURE,
        f"## Action durations for {code_span(pr['head']['sha'][:7])}",
        "",
        f"🔴 Over {limits['maxSeconds']}s · 🟠 Increase of at least {limits['increasePercent']}% "
        f"and {limits['increaseSeconds']}s · 🔵 No history",
        "",
        f"Baseline from successful runs before this pull request opened on {pr['created_at']}",
        "",
        "| Alert | Workflow | Job / step | This run | Mean | Change | Previous, newest first |",
        "| --- | --- | --- | ---: | ---: | ---: | --- |",
        *alerts,
    ])


def monitor(event, targets, limits):
    run = event.get("workflow_run")
    if run:
        if run["event"] not in ("pull_request", "pull_request_target") or run["conclusion"] != "success":
            return
        pr = pull_request(run)
    else:
        pr = api(f"pulls/{int(event['inputs']['pull_request'])}")
    if not pr or pr["state"] != "open" or (run and pr["head"]["sha"] != run["head_sha"]):
        return
    body = report(pr, targets, limits)
    publish(pr["number"], pr["head"]["sha"], SIGNATURE, body)


if __name__ == "__main__":
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    monitor(event, json.loads(os.environ["TARGETS"]), thresholds(os.environ))
