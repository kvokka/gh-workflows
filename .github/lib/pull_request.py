"""Read pull request data and maintain one bot comment per report."""

import json
import os
from pathlib import Path
from urllib.parse import quote

from github_api import api, retry

COMMENT_LIMIT = 60000


def read(path, sha):
    return api(f"contents/{quote(path)}?ref={sha}", raw=True)


def changed_files(number):
    return api(f"pulls/{number}/files?per_page=100", pages=True)


def update(signature, render):
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    # A later push starts no new run, so this one starts again on the new commit.
    while not refresh(event["pull_request"]["number"], signature, render):
        pass


def refresh(number, signature, render):
    pr = api(f"pulls/{number}")
    head = pr["head"]["sha"]
    base = api(f"compare/{pr['base']['sha']}...{head}?per_page=1")["merge_base_commit"][
        "sha"
    ]
    body = render(number, base, head, pr["html_url"])
    if body and len(body) > COMMENT_LIMIT:
        body = (
            body[:COMMENT_LIMIT].rsplit("\n", 1)[0]
            + f"\n\n[See the remaining changes]({pr['html_url']}/files)"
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
