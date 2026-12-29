"""Publish the reports as one comment. The files of the pull request stay data in a bare repository."""

import base64
import os
import re
import subprocess
import tempfile

import processes
from github_api import TransientError, retry
from laws.labels import Links
from laws.report import report
from laws.repository import Repository
from markdown_code import code_span
from pull_request import update
from vulnerabilities import render as findings

SIGNATURE = "<!-- gh-workflows:laws -->"
# Seconds for one attempt to fetch two commits without their history.
TIMEOUT = 60
TRANSIENT = re.compile(r"returned error: (?:408|429|5\d\d)|timed out|Could not resolve|Connection|early EOF|RPC failed", re.IGNORECASE)


def fetch(directory, url, token, *commits):
    """Copy the objects of the commits. Nothing gets checked out, so no code of the pull request can run."""
    server = os.environ["GITHUB_SERVER_URL"]
    # The environment keeps the token out of the arguments and out of the repository's configuration.
    secret = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": f"http.{server}/.extraheader",
           "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {secret}"}
    processes.run(["git", "init", "--quiet", "--bare", directory], check=True)

    def attempt():
        try:
            processes.run(["git", "-C", directory, "fetch", "--quiet", "--depth=1", "--no-tags", url, *commits],
                          env=env, timeout=TIMEOUT, check=True, stderr=subprocess.PIPE)
        except subprocess.TimeoutExpired:
            raise TransientError(f"no complete answer within {TIMEOUT} seconds") from None
        except subprocess.CalledProcessError as error:
            cause = error.stderr.decode(errors="replace").strip()
            if TRANSIENT.search(cause):
                raise TransientError(cause) from None
            raise RuntimeError(f"Fetching the pull request failed: {cause}") from None

    retry("Fetching the pull request", attempt)
    return Repository(directory)


def vulnerabilities():
    """Read the result of the other job. That job had the files of the pull request, so nothing vouches for its text."""
    try:
        return findings.load(os.environ["VULNERABILITIES"])
    except ValueError:
        return {"commit": "", "findings": [], "uncovered": [], "counts": dict.fromkeys(findings.KINDS, 0),
                "lockfiles": [], "unscanned": [],
                "failures": ["The job vulnerabilities gave no result. Its log has the cause"]}


def render(_number, base, head, _url):
    url = f"{os.environ['GITHUB_SERVER_URL']}/{os.environ['GITHUB_REPOSITORY']}"
    # The programs that read the files of the pull request get no token.
    token = os.environ.pop("GH_TOKEN")
    try:
        with tempfile.TemporaryDirectory() as directory:
            repository = fetch(directory, url, token, base, head)
            body = report(repository, base, head, Links(url), code_span(head[:7]))
    finally:
        os.environ["GH_TOKEN"] = token
    result = vulnerabilities()
    # A clean scan alone is no reason for a comment.
    if not body and findings.quiet(result):
        return None
    return "\n".join([SIGNATURE, *filter(None, [body and body + "\n", findings.render(result, head)])])


if __name__ == "__main__":
    update(SIGNATURE, render)
