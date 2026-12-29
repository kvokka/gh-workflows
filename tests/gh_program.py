"""Answer `gh api` as GitHub does. The tests install this file as `gh` beside its state.json.

The messages match gh 2.108.0. The rules follow the REST API documentation at https://docs.github.com/en/rest.
"""

import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import parse_qs, unquote

STATE = Path(__file__).with_name("state.json")
COMMENT_LIMIT = 65536
# The permission of GITHUB_TOKEN that each part of the API needs.
PERMISSIONS = {"contents": "contents", "compare": "contents", "actions": "actions",
               "pulls": "pull-requests", "issues": "pull-requests", "commits": "pull-requests"}


class Refusal(Exception):
    pass


def found(value, message="Not Found"):
    if value is None:
        raise Refusal(f"{message} (HTTP 404)")
    return value


def permit(data, area, *levels):
    if data["permissions"].get(PERMISSIONS.get(area)) not in levels:
        raise Refusal("Resource not accessible by integration (HTTP 403)")


def contents(tree, path, raw):
    if path in tree:
        return tree[path] if raw else {"type": "file", "path": path}
    children = {name[len(path) + 1:].split("/")[0] for name in tree if name.startswith(path + "/")}
    return found([{"path": f"{path}/{name}", "type": "file" if f"{path}/{name}" in tree else "dir"}
                  for name in sorted(children)] or None)


def workflow_runs(data, query, **fields):
    """Filter the runs by the query and sort them, newest first."""
    fields |= {name: query[name] for name in ("head_sha", "event") if name in query}
    before = query.get("created", "<~").removeprefix("<")
    runs = [run for run in data["runs"]
            if query.get("status") in (None, run["conclusion"]) and run["created_at"] < before
            and all(run[name] == value for name, value in fields.items())]
    return {"workflow_runs": sorted(runs, key=lambda run: (run["created_at"], run["id"]), reverse=True)}


def read(data, path, query, raw):
    match path.split("/"):
        case ["contents", *names]:
            ref = query.get("ref", "HEAD")
            return contents(found(data["trees"].get(ref), f"No commit found for the ref {ref}"), unquote("/".join(names)), raw)
        case ["compare", span]:
            return {"merge_base_commit": {"sha": found(data["mergeBases"].get(span))}}
        case ["pulls", number]:
            return found(data["pulls"].get(number))
        case ["pulls", number, "files"]:
            return found(data["files"].get(number))
        case ["issues", number, "comments"]:
            found(data["pulls"].get(number))
            return [comment for comment in data["comments"] if comment["issue"] == number]
        case ["commits", sha, "pulls"]:
            return [pull for pull in data["pulls"].values() if pull["head"]["sha"] == sha]
        case ["actions", "runs"]:
            return workflow_runs(data, query)
        case ["actions", "workflows", workflow, "runs"]:
            return workflow_runs(data, query, workflow_id=int(workflow))
        case ["actions", "runs", run, "attempts", attempt, "jobs"]:
            return {"jobs": found(data["jobs"].get(f"{run}/{attempt}"))}
    raise Refusal("Not Found (HTTP 404)")


def pages(answer, query):
    """Cut a list, or the only list of an object, into pages."""
    size = min(int(query.get("per_page", 30)), 100)
    name = next((name for name in ("workflow_runs", "jobs") if name in answer), None) if isinstance(answer, dict) else None
    items = answer[name] if name else answer
    parts = [items[start:start + size] for start in range(0, len(items), size)] or [[]]
    return [{"total_count": len(items), name: part} for part in parts] if name else parts


def comment_body(payload):
    body = payload.get("body")
    if not isinstance(body, str) or not body.strip():
        raise Refusal("Validation Failed (HTTP 422)\nBody can't be blank")
    if len(body) > COMMENT_LIMIT:
        raise Refusal(f"Validation Failed (HTTP 422)\nBody is too long (maximum is {COMMENT_LIMIT} characters)")
    return body


def write(data, method, path, payload):
    match method, path.split("/"):
        case "POST", ["issues", number, "comments"]:
            found(data["pulls"].get(number))
            identifier = 1 + max((comment["id"] for comment in data["comments"]), default=0)
            data["comments"].append({"id": identifier, "issue": number, "body": comment_body(payload),
                                     "user": {"login": "github-actions[bot]"}})
        case ("PATCH" | "DELETE"), ["issues", "comments", identifier]:
            comment = found(next((item for item in data["comments"] if item["id"] == int(identifier)), None))
            if method == "PATCH":
                comment["body"] = comment_body(payload)
            else:
                data["comments"].remove(comment)
        case _:
            raise Refusal("Not Found (HTTP 404)")
    return {}


def answer(data, method, endpoint, options):
    # A URL ends at an unquoted fragment.
    path, _, text = endpoint.partition("#")[0].partition("?")
    query = {name: values[-1] for name, values in parse_qs(text).items()}
    area = path.split("/")[0]
    if method != "GET":
        permit(data, area, "write")
        return write(data, method, path, json.load(sys.stdin) if "--input" in options else {})
    permit(data, area, "read", "write")
    raw = "Accept: application/vnd.github.raw+json" in options
    result = read(data, path, query, raw)
    # Contents and single objects have no pages.
    if path.startswith("contents/") or isinstance(result, dict) and not result.keys() & {"workflow_runs", "jobs"}:
        return result
    parts = pages(result, query)
    if "--slurp" in options and "--paginate" in options:
        return parts
    number = int(query.get("page", 1))
    return parts[number - 1] if number <= len(parts) else pages(type(result)(), query)[0]


def main():
    if not os.environ.get("GH_TOKEN"):
        sys.exit("gh: To use GitHub CLI in a GitHub Actions workflow, set the GH_TOKEN environment variable.")
    _, target, *options = sys.argv[1:]
    if not target.isprintable():
        sys.exit(f"parse {json.dumps(target)}: net/url: invalid control character in URL")
    data = json.loads(STATE.read_text())
    method = options[options.index("--method") + 1] if "--method" in options else "GET"
    prefix = f"repos/{data['repository']}/"
    with STATE.with_name("calls").open("a") as calls:
        calls.write(f"{method} {target.removeprefix(prefix)}\n")
    # A fault is a message to fail with, "hang", or "lost", which applies a write and drops the answer.
    faults = data["faults"].get(method)
    fault = faults.pop(0) if faults else None
    result = None
    if fault in (None, "lost"):
        try:
            if not target.startswith(prefix):
                raise Refusal("Not Found (HTTP 404)")
            result = answer(data, method, target.removeprefix(prefix), options)
        except Refusal as error:
            sys.exit(f"gh: {error}")
    if fault or method != "GET":
        STATE.write_text(json.dumps(data))
    if fault == "hang":
        time.sleep(30)
    if fault:
        sys.exit({"lost": "gh: HTTP 502"}.get(fault, fault))
    sys.stdout.write(result if isinstance(result, str) else json.dumps(result))


if __name__ == "__main__":
    main()
