"""Look up the pinned tools and actions in the OSV database.

A finding fails the check when the latest release is free of it. The report lists
every other finding too, but only a release from the publisher can resolve those.
"""

import json
import re
import subprocess
import sys

ACTIONS = '.. | select(tag == "!!map" and has("uses")) | .uses | . + " " + line_comment'


def read(query, *patterns):
    """Collect values from the YAML files that Git knows about."""
    files = subprocess.check_output(["git", "ls-files", "--", *patterns], text=True).splitlines()
    if not files:
        raise ValueError(f"No files match {' '.join(patterns)}")
    output = subprocess.check_output(["yq", "-r", query, *files], text=True)
    return [line for line in output.splitlines() if line.strip() and line != "---"]


def dependencies():
    for line in read(ACTIONS, ".github/workflows/*.y*ml", ".github/actions/*/action.y*ml"):
        uses, _, comment = line.partition(" ")
        if uses.startswith("./"):
            continue
        name, _, version = uses.partition("@")
        if re.fullmatch("[0-9a-f]{40}", version):
            # The database lists releases, so a commit hash needs its tag in the comment.
            version = comment.strip()
            if not re.fullmatch(r"v?\d[\w.-]*", version):
                raise ValueError(f"{uses}: add the release tag as a comment")
        yield f"github:{'/'.join(name.split('/')[:2])}@{version}"


def audit(*names):
    command = ["mise", "audit", "--no-global", "--json", *names]
    result = subprocess.run(command, text=True, capture_output=True, timeout=60)
    try:
        report = json.loads(result.stdout)
    except ValueError:
        report = None
    # The report omits a version that didn't resolve. Only the exit code and the errors reveal it.
    incomplete = result.returncode and not (report and report["vulnerabilities"])
    if report is None or incomplete or "mise ERROR" in result.stderr:
        raise RuntimeError(f"{' '.join(command)} gave no complete report:\n{result.stderr}")
    return report


def newer_release_helps(finding):
    """Assume that an update helps if the latest release is unknown."""
    try:
        latest = audit(f"{finding['tool']}@latest")
    except RuntimeError:
        return True
    return finding["id"] not in {item["id"] for item in latest["vulnerabilities"]}


def main():
    reports = [audit(), audit(*sorted(set(dependencies())))]
    failed = False
    findings = {(item["tool"], item["version"], item["id"]): item for report in reports for item in report["vulnerabilities"]}
    for finding in findings.values():
        update = newer_release_helps(finding)
        failed |= update
        action = "Update it" if update else "The latest release has it too"
        print(f"{finding['tool']} {finding['version']}: {finding['summary']} ({finding['url']}). {action}.")
    for tool, version in {(item["tool"], item["version"]): None for report in reports for item in report["unchecked"]}:
        print(f"{tool} {version}: no advisory source covers it.")
    return failed


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"audit: {error}")
