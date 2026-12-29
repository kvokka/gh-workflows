"""Ask the sources of advisories. An answer that lacks something counts as a failure, never as a clean result."""

import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

import processes
from vulnerabilities.inventory import collect

SERVER = "https://github.com"
# Seconds for one program, with its own retries.
TIMEOUT = 90
UNRESOLVED = re.compile(r"the version did not resolve: (.+)")
# mise ends the whole audit at a tool that exists on another system alone.
ELSEWHERE = re.compile(r"no version of (\S+) is configured")
LEVELS = ((9, "critical"), (7, "high"), (4, "medium"), (0, "low"))


def program(*command, cwd, codes):
    """Return the result, or raise with the last words of the program."""
    # The settings of the caller for mise don't belong to the scan.
    env = {key: value for key, value in os.environ.items() if key not in ("MISE_ENV", "MISE_LOCKED")} | {"GIT_TERMINAL_PROMPT": "0"}
    if command[0] != "mise":
        for name in ("GH_TOKEN", "GITHUB_TOKEN", "MISE_GITHUB_TOKEN"):
            env.pop(name, None)
    try:
        result = processes.run(command, cwd=cwd, env=env, timeout=TIMEOUT, text=True,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError:
        raise RuntimeError(f"{command[0]} isn't installed. Add it to [tools] in mise.toml") from None
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{command[0]} gave no answer within {TIMEOUT} seconds") from None
    if result.returncode not in codes:
        words = [line.strip() for line in result.stderr.splitlines() if "rror" in line]
        raise RuntimeError(f"{command[0]} failed: {(words or [f'exit code {result.returncode}'])[0]}")
    return result


def advisories(names):
    """Return the report of mise and the names whose version doesn't exist."""
    if not names:
        return {"vulnerabilities": [], "unchecked": []}, []
    elsewhere = []
    while True:
        report, missing, stopper = ask(names)
        if report:
            report["unchecked"] += [{"tool": name, "version": ""} for name in elsewhere]
            return report, missing
        elsewhere.append(stopper)
        names = [name for name in names if name.rpartition("@")[0] != stopper]
        if not names:
            return {"vulnerabilities": [], "unchecked": [{"tool": name, "version": ""} for name in elsewhere]}, []


def ask(names):
    """Return the report and the missing names, or the tool that stopped the audit."""
    # An empty folder has no configuration that mise could load.
    with tempfile.TemporaryDirectory() as folder:
        result = program("mise", "audit", "--no-global", "--json", "--", *names, cwd=folder, codes=(0, 1))
    missing = [name.strip() for match in UNRESOLVED.findall(result.stderr) for name in match.split(",")]
    errors = [line for line in result.stderr.splitlines() if "mise ERROR" in line and "did not resolve" not in line
              and not re.search(r"ERROR (?:Version:|Run with)", line)]
    stopper = ELSEWHERE.search(result.stderr)
    if stopper and any(name.rpartition("@")[0] == stopper[1] for name in names):
        return None, [], stopper[1]
    try:
        report = json.loads(result.stdout)
    except ValueError:
        report = None
    if report is None or errors or (result.returncode and not report["vulnerabilities"] and not missing):
        cause = errors[0].partition("mise ERROR")[2].strip() if errors else "it gave no report"
        raise RuntimeError(f"mise audit failed: {cause}")
    return report, missing, None


def answers(asked, version):
    """Return whether a version is the one that a short version such as 1.7 stands for."""
    return not asked[:1].isdigit() or f"{version}.".startswith(f"{asked}.")


def release(action):
    """Return the tag of the highest release of an action, or nothing if GitHub doesn't tell."""
    address = f"{SERVER}/{action.removeprefix('github:')}"
    try:
        answer = program("git", "ls-remote", "--tags", "--refs", address, cwd=None, codes=(0,))
    except RuntimeError:
        return ""
    tags = re.findall(r"(?m)refs/tags/(v?\d+\.\d+\.\d+)$", answer.stdout)
    return max(tags, key=order, default="")


def tools(found, result):
    places = found.tools | found.actions
    report, missing = advisories(sorted(places))
    result["failures"] += [f"{name} has no such version" for name in missing]
    result["uncovered"] |= {item["tool"].removeprefix("github:") if f"{item['tool']}@{item['version']}" in found.actions
                            else item["tool"] for item in report["unchecked"]}
    affected = sorted({item["tool"] for item in report["vulnerabilities"]})
    actions = {pin.rpartition("@")[0] for pin in found.actions}
    # mise finds the latest release of a tool, but not of an action.
    newest = {name: release(name) if name in actions else "latest" for name in affected}
    latest, missing = advisories([f"{name}@{version}" for name, version in newest.items() if version])
    unknown = {name for name, version in newest.items() if not version or f"{name}@{version}" in missing}
    still = {(item["tool"], item["id"]) for item in latest["vulnerabilities"]}
    for item in report["vulnerabilities"]:
        name = item["tool"]
        asked = next((pin for pin in places if pin.rpartition("@")[0] == name and answers(pin.rpartition("@")[2], item["version"])), "")
        result["findings"].append({
            "kind": "tool", "name": name.removeprefix("github:"), "version": item["version"], "where": places.get(asked, ""),
            "id": item["id"], "summary": item.get("summary") or "", "severity": item.get("severity") or "",
            "update": None if name in unknown else (name, item["id"]) not in still, "fixed": "",
        })


def order(version):
    return tuple(map(int, re.findall(r"\d+", version)))


def fixes(package, vulnerability):
    """Return the versions that end a range of affected versions around the installed one."""
    installed = order(package["version"])
    for affected in vulnerability.get("affected", []):
        if affected.get("package", {}).get("name") != package["name"]:
            continue
        for part in affected.get("ranges", []):
            start = None
            for event in part.get("events", []):
                start = event.get("introduced", start)
                if part.get("type") != "GIT" and "fixed" in event and order(start or "0") <= installed < order(event["fixed"]):
                    yield event["fixed"]


def packages(root, result):
    # Exit code 1 means findings and 128 no lockfile. A lockfile it can't parse shows up in the messages alone.
    answer = program("osv-scanner", "scan", "source", "--recursive", "--format=json", "--all-packages", "--no-call-analysis=all", ".",
                     cwd=root, codes=(0, 1, 128))
    for line in answer.stderr.splitlines():
        if line.startswith("Error running"):
            path = re.search(r"extractor: (.+?): could not", line)
            name = os.path.relpath(f"/{path[1].lstrip('/')}", Path(root).resolve()) if path else "a lockfile"
            result["failures"].append(f"{name} can't be read")
    if answer.returncode == 128:
        return
    for source in json.loads(answer.stdout)["results"]:
        result["counts"]["lockfiles"] += 1
        where = os.path.relpath(source["source"]["path"], Path(root).resolve())
        for item in source["packages"]:
            known = {entry["id"]: entry for entry in item.get("vulnerabilities", [])}
            for group in item.get("groups", []):
                entry = known[group["ids"][0]]
                fixed = sorted({version for name in group["ids"] for version in fixes(item["package"], known[name])}, key=order)
                score = float(group.get("max_severity") or 0)
                result["findings"].append({
                    "kind": "package", "name": item["package"]["name"], "version": item["package"]["version"], "where": where, "id": entry["id"],
                    "summary": entry.get("summary") or "", "update": bool(fixed), "fixed": fixed[0] if fixed else "",
                    "severity": next(level for least, level in LEVELS if score >= least) if score else "",
                })


def scan(root):
    found = collect(root)
    result = {
        "commit": "", "findings": [], "uncovered": set(found.uncovered), "failures": list(found.failures),
        "counts": {"tools": len(found.tools), "actions": len(found.actions), "lockfiles": 0},
    }
    for source in (lambda: tools(found, result), lambda: packages(root, result)):
        try:
            source()
        except (KeyError, RuntimeError, TypeError, ValueError) as error:
            result["failures"].append(str(error) if isinstance(error, RuntimeError) else "an answer has an unknown format")
    result["uncovered"] = sorted(result["uncovered"])
    return result
