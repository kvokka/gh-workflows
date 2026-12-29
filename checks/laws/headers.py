"""Read the YAML headers of Markdown files with yq."""

import json
import os
import re
import subprocess
from functools import cache

import processes
from markdown import front_matter_end

# Any working yq reads this header.
PROBE = json.dumps("valid: true\n")
SELF, SHARED = "self", "shared"
REPOSITORY = re.compile(r"[a-zA-Z0-9-]+/(?!\.{1,2}$)[a-zA-Z0-9_.-]+")


class ProgramError(subprocess.SubprocessError):
    """The program failed, whatever the document says. Callers that accept invalid documents must not catch this."""


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate YAML key {key!r}")
        result[key] = value
    return result


def parse(document):
    try:
        return processes.run(
            ["yq", "--yaml-fix-merge-anchor-to-spec=true", "-p=json", "-o=json", "-I=0", "from_yaml", "-"],
            data=document, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            # Garbage collection takes most of the time of such a short Go process.
            env={**os.environ, "GOGC": "off"},
        )
    except OSError as error:
        raise ProgramError(f"Cannot run yq: {error}. Add yq to [tools] in mise.toml") from error


@cache
def read(path, text):
    """Return the header of a document as a table. It is empty in a document without one."""
    lines = text.splitlines()
    end = front_matter_end(lines)
    if not end:
        return {}
    result = parse(json.dumps("\n".join(lines[1:end - 1]) + "\n"))
    if result.returncode or len(result.stdout.splitlines()) != 1:
        # yq exits with 1 for an invalid header and for its own failure. A signal always means the latter.
        if result.returncode < 0 or parse(PROBE).stdout != '{"valid":true}\n':
            cause = result.stderr.strip() or f"It stopped with code {result.returncode}"
            raise ProgramError(f"Outdated or broken program: yq. Update it in mise.toml. {cause}")
        raise ValueError(f"Invalid header in {path}: {result.stderr.strip()}")
    header = json.loads(result.stdout, object_pairs_hook=unique)
    if header is None:
        return {}
    if not isinstance(header, dict):
        raise ValueError(f"Expected a table in the header of {path}")
    return header


def scope(header):
    """Return the audience a header names: self, shared for every repository, or shared:owner/repo for a platform."""
    value = header.get("scope", SELF)
    if value in (SELF, SHARED):
        return value
    if not isinstance(value, str) or not REPOSITORY.fullmatch(value.removeprefix("shared:")):
        raise ValueError(f"Invalid scope {value!r}. Use self, owner/repo, shared:owner/repo or shared")
    # A repository can name itself instead of self.
    return value if value.startswith("shared:") else SELF


def reach(value):
    """Order audiences from one repository to all of them."""
    return 0 if value == SELF else 2 if value == SHARED else 1
