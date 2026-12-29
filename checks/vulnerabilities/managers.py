"""The package managers that look up their own lockfile without running code of the project."""

import json
import re
from dataclasses import dataclass
from typing import Callable


def bun_advisories(report):
    for package, entries in report.items():
        for entry in entries:
            yield package, entry | {"range": entry["vulnerable_versions"]}


def bun_versions(text, package):
    # The lockfile of Bun has trailing commas, so no parser for JSON reads it.
    return re.findall(rf'"{re.escape(package)}@(\d[^"]*)"', text)


def npm_advisories(report):
    if "vulnerabilities" not in report:
        raise RuntimeError(report.get("message") or report.get("error", {}).get("summary") or "it gave no report")
    for package, entry in report["vulnerabilities"].items():
        # A plain name stands for a package that only depends on an affected one.
        yield from ((package, cause) for cause in entry["via"] if isinstance(cause, dict))


def npm_versions(text, package):
    return [entry["version"] for path, entry in json.loads(text).get("packages", {}).items()
            if "version" in entry and package == (entry.get("name") or path.rpartition("node_modules/")[2])]


@dataclass(frozen=True)
class Manager:
    tool: str  # The tool of mise that brings the program.
    command: tuple
    advisories: Callable  # Yield each package of the report with an advisory.
    versions: Callable  # Return the versions of a package in the lockfile.


MANAGERS = {
    "bun.lock": Manager("bun", ("bun", "audit", "--json"), bun_advisories, bun_versions),
    "package-lock.json": Manager("node", ("npm", "audit", "--package-lock-only", "--json"), npm_advisories, npm_versions),
}
