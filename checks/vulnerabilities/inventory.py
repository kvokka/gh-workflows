"""Read which tools and actions a repository pins. Its files stay data: mise never loads them."""

import os
import re
import subprocess
import tomllib
from pathlib import Path, PurePosixPath

import processes

# The files that mise reads, also in a folder that somebody deploys to ~/.config/mise.
CONFIG = re.compile(r"(?:.*/)?(?:\.?mise(?:\.[\w-]+)*|\.?mise/config(?:\.[\w-]+)*|\.?mise/conf\.d/[^/]+)\.toml")
ACTIONS = re.compile(r"\.github/workflows/[^/]+\.ya?ml|(?:.*/)?action\.ya?ml")
USES = '.. | select(tag == "!!map" and has("uses")) | .uses | . + " " + line_comment'
# Other backends run code of a plugin to list versions, so their tools count as not covered.
BACKENDS = {"aqua", "cargo", "conda", "core", "dotnet", "gem", "github", "gitlab", "go", "http", "npm", "pipx", "s3", "spm", "ubi"}
TOOL = re.compile(r"(?:([a-z]+):)?@?[\w][\w./+-]*(?:\[[\w,=./+-]*\])?")
VERSION = re.compile(r"v?\d[\w.+-]*|latest|lts|stable")
ACTION = re.compile(r"([\w.-]+/[\w.-]+)(?:/[\w./-]+)?@([\w./-]+)")


BUN = "bun.lock"
# Nothing that a project already has looks these up without a new tool.
LOCKFILES = {
    "Cargo.lock", "Gemfile.lock", "Pipfile.lock", "bun.lockb", "composer.lock", "deno.lock", "go.sum", "npm-shrinkwrap.json",
    "package-lock.json", "pdm.lock", "pnpm-lock.yaml", "poetry.lock", "uv.lock", "yarn.lock",
}


class Inventory:
    def __init__(self):
        self.tools, self.actions = {}, {}
        self.bun, self.unscanned = [], []
        # Names that no source of advisories can answer for, and files that nobody could read.
        self.uncovered, self.failures = set(), []


def files(root):
    listed = processes.output(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=root)
    for name in os.fsdecode(listed).split("\0"):
        path = Path(root) / name
        if name and path.is_file() and not path.is_symlink():
            yield name


def versions(entry):
    """Return the versions that an entry of [tools] asks for."""
    for item in entry if isinstance(entry, list) else [entry]:
        value = item.get("version", "latest") if isinstance(item, dict) else item
        yield str(value).removeprefix("prefix:")


def locked(path):
    """Return the installed version for each tool and version that a lockfile resolves."""
    if not path.is_file() or path.is_symlink():
        return {}
    result = {}
    for name, entries in tomllib.loads(path.read_text()).get("tools", {}).items():
        for entry in entries if isinstance(entries, list) else [entries]:
            result.update({(name, str(asked)): str(entry["version"]) for asked in entry.get("specifiers", [])})
    return result


def read_tools(root, name, found):
    path = Path(root) / name
    tools = tomllib.loads(path.read_text()).get("tools", {})
    pins = locked(path.with_name("mise.lock"))
    for tool, entry in tools.items():
        for asked in versions(entry):
            version = pins.get((tool, asked), asked)
            match = TOOL.fullmatch(tool)
            if match and VERSION.fullmatch(version) and (match[1] is None or match[1] in BACKENDS):
                found.tools.setdefault(f"{tool}@{version}", name)
            else:
                found.uncovered.add(tool)


def read_actions(root, name, found):
    output = processes.output(["yq", "-r", USES, f"./{name}"], cwd=root, text=True, stderr=subprocess.PIPE)
    for line in output.splitlines():
        uses, _, comment = line.strip().partition(" ")
        if not uses or uses == "---" or uses.startswith("./"):
            continue
        match = ACTION.fullmatch(uses)
        version = match and match[2]
        if match and re.fullmatch("[0-9a-f]{40}", version):
            # The database lists releases, so a commit needs its release in the comment.
            version = comment.strip().lstrip("# ")
        if match and re.fullmatch(r"v?\d[\w.-]*", version):
            found.actions.setdefault(f"github:{match[1]}@{version}", name)
        else:
            found.uncovered.add(match[1] if match else uses)


def collect(root):
    found = Inventory()
    for name in files(root):
        base = PurePosixPath(name).name
        if base == BUN:
            found.bun.append(name)
        elif base in LOCKFILES:
            found.unscanned.append(name)
        reader = read_tools if CONFIG.fullmatch(name) else read_actions if ACTIONS.fullmatch(name) else None
        if not reader:
            continue
        try:
            reader(root, name, found)
        except (AttributeError, KeyError, RecursionError, TypeError, ValueError, subprocess.SubprocessError):
            # The cause can quote the file, and only its name is needed to find it.
            found.failures.append(f"{PurePosixPath(name)} can't be read")
    return found
