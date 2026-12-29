"""Read pull request data and maintain one bot comment per report."""

import json
import os
from pathlib import Path
from urllib.parse import quote

from github_api import api, retry

# GitHub rejects a comment above 65,536 characters.
COMMENT_LIMIT = 65500


def read(path, sha):
    return api(f"contents/{quote(path)}?ref={sha}", raw=True)


def changed_files(number):
    return api(f"pulls/{number}/files?per_page=100", pages=True)


def can_comment(pull):
    """GitHub gives a run for a fork or for Dependabot a token that only reads."""
    source = pull["head"]["repo"]
    return bool(source) and source["full_name"] == os.environ["GITHUB_REPOSITORY"] and pull["user"]["login"] != "dependabot[bot]"


def summarize(number, render):
    """Show the report on the page of the run when it can't be a comment."""
    body = render(number, *revisions(number)) or "Nothing to report."
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as summary:
        summary.write(body + "\n")
    print("::notice::This run can't comment on the pull request. The report is in the summary of the run.")


def update(signature, render):
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    if not can_comment(event["pull_request"]):
        summarize(event["pull_request"]["number"], render)
        return
    # A later push starts no new run, so this one starts again on the new commit.
    while not refresh(event["pull_request"]["number"], signature, render):
        pass


def revisions(number):
    """Return the merge base, the head and the address of the pull request as they are now."""
    pr = api(f"pulls/{number}")
    head = pr["head"]["sha"]
    base = api(f"compare/{pr['base']['sha']}...{head}?per_page=1")["merge_base_commit"][
        "sha"
    ]
    return base, head, pr["html_url"]


def refresh(number, signature, render):
    base, head, url = revisions(number)
    body = render(number, base, head, url)
    if body and len(body) > COMMENT_LIMIT:
        body = (
            body[:COMMENT_LIMIT].rsplit("\n", 1)[0]
            + f"\n\n[See the remaining changes]({url}/files)"
        )
    return publish(number, head, signature, body)


def publish(number, head, signature, body):
    """Return whether the head still matched. Otherwise the comment stays as it was."""
    # A lost answer leaves the write unknown. Each attempt compares the comments first.
    return retry(
        f"Updating the report on pull request {number}",
        lambda: reconcile(number, head, signature, body),
    )


def reconcile(number, head, signature, body):
    comments = api(f"issues/{number}/comments?per_page=100", pages=True)
    reports = [
        c
        for c in comments
        if c["user"]["login"] == "github-actions[bot]"
        and c["body"].startswith(signature)
    ]
    if api(f"pulls/{number}")["head"]["sha"] != head:
        return False
    # A write that seemed lost can land late and leave a second comment.
    for extra in reports[1:]:
        api(f"issues/comments/{extra['id']}", method="DELETE")
    if reports:
        if body != reports[0]["body"]:
            api(
                f"issues/comments/{reports[0]['id']}",
                method="PATCH" if body else "DELETE",
                body=body,
            )
    elif body:
        api(f"issues/{number}/comments", method="POST", body=body)
    return True
