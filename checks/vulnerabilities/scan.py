"""Ask the sources of advisories. An answer that lacks something counts as a failure, never as a clean result."""

import json
import operator
import os
import re
import subprocess
import tempfile
from functools import partial
from pathlib import Path, PurePosixPath

import processes
from vulnerabilities.inventory import collect
from vulnerabilities.managers import MANAGERS

SERVER = "https://github.com"
# Seconds for one program, with its own retries.
TIMEOUT = 90
UNRESOLVED = re.compile(r"the version did not resolve: (.+)")
# mise ends the whole audit at a tool that exists on another system alone.
ELSEWHERE = re.compile(r"no version of (\S+) is configured")
# The words of npm advisories in those of the other sources.
SEVERITIES = {"critical": "critical", "high": "high", "moderate": "medium", "low": "low"}


def program(*command, cwd, codes, token=True):
    """Return the result, or raise with the last words of the program."""
    # The settings of the caller for mise don't belong to the scan.
    env = {key: value for key, value in os.environ.items() if key not in ("MISE_ENV", "MISE_LOCKED")} | {"GIT_TERMINAL_PROMPT": "0"}
    if not token:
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
        answer = program("git", "ls-remote", "--tags", "--refs", address, cwd=None, codes=(0,), token=False)
    except RuntimeError:
        return ""
    tags = re.findall(r"(?m)refs/tags/(v?\d+\.\d+\.\d+)$", answer.stdout)
    return max(tags, key=order, default="")


def tools(found, result):
    places = found.tools | found.actions
    report, missing = advisories(sorted(places))
    result["failures"] += [f"{name} has no such version" for name in missing]
    unknown = {f"{item['tool']}@{item['version']}" for item in report["unchecked"]} | {item["tool"] for item in report["unchecked"]}
    for kind, pins in (("tools", found.tools), ("actions", found.actions)):
        result["counts"][kind] = sum(not unknown.intersection((pin, pin.rpartition("@")[0])) and pin not in missing for pin in pins)
    result["uncovered"] |= {item["tool"].removeprefix("github:") if f"{item['tool']}@{item['version']}" in found.actions
                            else item["tool"] for item in report["unchecked"]}
    affected = sorted({item["tool"] for item in report["vulnerabilities"]})
    actions = {pin.rpartition("@")[0] for pin in found.actions}
    # mise finds the latest release of a tool, but not of an action.
    newest = {name: release(name) if name in actions else "latest" for name in affected}
    latest, absent = advisories([f"{name}@{version}" for name, version in newest.items() if version])
    unknown = {name for name, version in newest.items() if not version or f"{name}@{version}" in absent}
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


def within(version, limits):
    """Return whether a version meets every comparison in a text such as ">=1.0.0 <1.2.6"."""
    tests = {">=": operator.ge, "<=": operator.le, ">": operator.gt, "<": operator.lt, "=": operator.eq, "": operator.eq}
    return all(tests[sign](order(version), order(limit)) for sign, limit in re.findall(r"([<>]?=?)\s*v?(\d[\w.+-]*)", limits))


def packages(root, name, manager, pin, result):
    """Ask a package manager about a copy of its lockfile, so that no setting or script of the project applies."""
    label = f"{' '.join(manager.command[:2])} of {name}"
    text = (Path(root) / name).read_text()
    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / PurePosixPath(name).name).write_text(text)
        # The programs refuse to start without this file, and read the packages from the lockfile.
        (Path(folder) / "package.json").write_text("{}")
        answer = program("mise", "exec", pin, "--", *manager.command, cwd=folder, codes=(0, 1), token=False)
    try:
        advisories = list(manager.advisories(json.loads(answer.stdout)))
    except ValueError:
        cause = next((line for line in answer.stderr.splitlines() if "error" in line.lower()), "it gave no report")
        raise RuntimeError(f"{label} failed: {cause}") from None
    except RuntimeError as error:
        raise RuntimeError(f"{label} failed: {error}") from None
    found = {}
    for package, entry in advisories:
        for version in sorted(set(manager.versions(text, package)), key=order) or [""]:
            limits = next((part for part in entry["range"].split("||") if version and within(version, part)), None)
            if version and limits is None:
                continue
            end = re.search(r"<\s*(\d[\w.+-]*)", limits or "")
            identifier = entry["url"].rpartition("/")[2]
            # One advisory can have an entry for each line of releases.
            found[package, version, identifier] = {
                "kind": "package", "name": package, "version": version, "where": name, "id": identifier, "summary": entry["title"],
                "severity": SEVERITIES.get(entry["severity"], ""), "update": bool(end), "fixed": end[1] if end else "",
            }
    result["findings"] += found.values()
    result["lockfiles"].append(name)


def scan(root):
    found = collect(root)
    result = {
        "commit": "", "findings": [], "uncovered": set(found.uncovered), "failures": list(found.failures),
        "counts": {"tools": 0, "actions": 0}, "lockfiles": [], "unscanned": [],
    }
    sources = [partial(tools, found, result)]
    for name in found.lockfiles:
        manager = MANAGERS.get(PurePosixPath(name).name)
        pin = manager and max((pin for pin in found.tools if pin.startswith(f"{manager.tool}@")), key=order, default=None)
        if pin:
            sources.append(partial(packages, root, name, manager, pin, result))
        else:
            result["unscanned"].append(name)
    for source in sources:
        try:
            source()
        except (AttributeError, KeyError, RuntimeError, TypeError, ValueError) as error:
            result["failures"].append(str(error) if isinstance(error, RuntimeError) else "an answer has an unknown format")
    return result | {"uncovered": sorted(result["uncovered"]), "unscanned": sorted(result["unscanned"])}
