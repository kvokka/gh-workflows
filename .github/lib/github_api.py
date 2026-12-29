"""Call the GitHub API for the current repository."""

import itertools
import json
import os
import re
import subprocess
import time

CALL_SECONDS = 30
RETRY_SECONDS = 90
# gh puts the status in parentheses when GitHub explains the error. Without
# them, a proxy or an overloaded server answered instead of the API.
TRANSIENT = re.compile(
    r"\(HTTP (?:408|429|5\d\d)\)|^gh: HTTP \d{3}|^error connecting to |^(?:Get|Post|Patch|Delete) \"",
    re.MULTILINE,
)


class TransientError(RuntimeError):
    """The request failed or its answer got lost. A write may have taken effect."""


def retry(operation, attempt):
    """Repeat an attempt after transient faults until the time runs out."""
    deadline = time.monotonic() + RETRY_SECONDS
    for number in itertools.count(1):
        try:
            return attempt()
        except TransientError as exc:
            delay = 2 ** (number - 1)
            if time.monotonic() + delay >= deadline:
                raise RuntimeError(f"{operation} failed after {number} attempts: {exc}") from exc
        time.sleep(delay)


def call(args, payload):
    try:
        result = subprocess.run(
            args,
            input=json.dumps(payload) if payload is not None else None,
            text=True,
            capture_output=True,
            check=False,
            timeout=CALL_SECONDS,
        )
    except subprocess.TimeoutExpired:
        raise TransientError(f"no complete answer within {CALL_SECONDS} seconds") from None
    if result.returncode and TRANSIENT.search(result.stderr):
        raise TransientError(result.stderr.strip())
    return result


def api(endpoint, *, pages=False, raw=False, method=None, body=None, payload=None):
    """Retry reads. After a TransientError from a write, look up its result first."""
    args = ["gh", "api", f"repos/{os.environ['GITHUB_REPOSITORY']}/{endpoint}"]
    if pages:
        args.extend(["--paginate", "--slurp"])
    if raw:
        args.extend(["-H", "Accept: application/vnd.github.raw+json"])
    if method:
        args.extend(["--method", method])
    if body is not None:
        payload = {"body": body}
    if payload is not None:
        args.extend(["--input", "-"])
    operation = f"{method or 'GET'} {endpoint}"
    if method:
        result = call(args, payload)
    else:
        result = retry(operation, lambda: call(args, payload))
    if result.returncode:
        if raw and "HTTP 404" in result.stderr:
            return None
        raise RuntimeError(f"{operation} failed: {result.stderr.strip()}")
    if raw or method:
        return result.stdout
    data = json.loads(result.stdout)
    if isinstance(pages, str):
        return [item for page in data for item in page[pages]]
    return [item for page in data for item in page] if pages else data
