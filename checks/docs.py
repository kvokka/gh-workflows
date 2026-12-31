#!/usr/bin/env -S python3 -B
"""Check the prose of the project with Vale and its links with Lychee, from the root of the project.

Exit status: 0 no findings, 1 a finding, no file to check, a missing program or a timeout, 128 plus the signal after an
interruption.
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from pathlib import Path

import processes
from generated import lockfiles

# Seconds for the whole check.
LIMIT = 300
# An online check requests the links that people follow.
WEB = (
    # Blanks out the addresses that only programs read.
    f"--preprocess={Path(__file__).resolve().with_name('links.sh')}",
    "--exclude-all-private",
    # Names that only a local network resolves: a single label as in Compose, and the domains reserved for private use.
    r"--exclude=^https?://([^/.:]+|[^/:]+\.(internal|local))(:\d+)?(/|$)",
    # A brace, which a template or code still has to fill in.
    "--exclude=(?i)^https?://.*%7B",
)


def is_binary(path):
    """Tell binary files apart the way Git does, by a zero byte near the start. Vale reads them as prose."""
    with path.open("rb") as file:
        return b"\0" in file.read(8000)


def project_files():
    paths = processes.output(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"])
    for name in paths.split(b"\0"):
        path = Path(os.fsdecode(name))
        if path.is_file() and not path.is_symlink() and not is_binary(path):
            yield str(path)


def pinned(entry):
    """Return the version from a [tools] entry of mise.toml. It can stop after the first numbers."""
    if isinstance(entry, list):
        entry = entry[0] if entry else None
    if isinstance(entry, dict):
        entry = entry.get("version")
    # shortcut: a pin without a plain number, such as latest, accepts any version, until a project needs more.
    number = re.fullmatch(r"v?(\d+(?:\.\d+)*)", str(entry))
    return number and number[1]


def find(name, version, source):
    """Return the first program on PATH with this version, or say which one the user has to install."""
    rejected = []
    for directory in dict.fromkeys(os.get_exec_path()):
        path = shutil.which(name, path=directory)
        if path and not version:
            return path
        if path:
            try:
                result = processes.run([path, "--version"], text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            except (OSError, subprocess.SubprocessError) as error:
                rejected.append(f"Cannot run {path}: {error}.")
                continue
            found = re.search(r"\d+(?:\.\d+)+", result.stdout)
            if result.returncode or not found:
                rejected.append(f"{path} --version failed with code {result.returncode}. {result.stderr.strip()}")
            elif f"{found[0]}.".startswith(f"{version}."):
                return path
            else:
                rejected.append(f"Found {found[0]} at {path}.")
    program = f"{name} {version}" if version else name
    remedy = f"Install the version from {source}." if version else f"Add it to [tools] in {source}."
    print(f"{program} isn't on PATH. {remedy}", *rejected, file=sys.stderr)
    return None


def run(*command, deadline, findings=False):
    # A file keeps the output so far when a timeout or a signal ends the program.
    with tempfile.TemporaryFile() as log:
        try:
            result = processes.run(command, timeout=max(0, deadline - time.monotonic()), stdout=log, stderr=subprocess.STDOUT)
        except OSError as error:
            print(error, file=sys.stderr)
            return False
        except subprocess.TimeoutExpired:
            print(f"Stopped {Path(command[0]).name}. The documentation check timed out after {LIMIT} seconds.", file=sys.stderr)
            return False
        finally:
            log.seek(0)
            output = log.read()
            sys.stdout.buffer.write(output)
            sys.stdout.flush()
    # Vale's line format is silent on clean files. Warnings and skipped
    # rules can produce diagnostics even when the exit code is zero.
    return result.returncode == 0 and not (findings and output)


def check(files, *, offline=False):
    if not files:
        print("No file to check. Run the check in the root of a project that has text files.", file=sys.stderr)
        return False
    deadline = time.monotonic() + LIMIT
    project = Path.cwd() / "mise.toml"
    pins = tomllib.loads(project.read_text()).get("tools", {}) if project.is_file() else {}
    prose_tool, link_tool = (find(name, pinned(pins.get(name)), project) for name in ("vale", "lychee"))
    vale = ("--config=.vale.ini", "--no-global", "--no-color")
    prose = prose_tool and run(prose_tool, "sync", *vale, "--if-needed", "--plain-progress", deadline=deadline)
    if prose:
        prose = run(prose_tool, *vale, "--cache", "--output=line", "--", *files, deadline=deadline, findings=True)
    options = ["--offline"] if offline else WEB
    # Nobody writes or follows the links there, and a service can refuse so many requests.
    skipped = lockfiles(files)
    pages = [name for name in files if name not in skipped]
    links = link_tool and (not pages or run(link_tool, "--cache", *options, "--include-fragments",
                "--root-dir", ".", "--no-progress", "--mode", "plain", "--", *pages, deadline=deadline))
    return bool(prose and links)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="Limit Lychee to local links")
    parser.add_argument("files", nargs="*", help="Paths to check (default: all project files)")
    args = parser.parse_args()
    processes.stop_with_parent()
    try:
        passed = check(args.files or list(project_files()), offline=args.offline)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
    sys.exit(not passed)
