"""Compare TOML as data. Never load the pull request's mise environment."""

import json
import os
import re
import tomllib
from pathlib import Path
from urllib.parse import quote

from markdown_code import code_span
from pull_request import changed_files, read, update

SIGNATURE = "<!-- gh-workflows:environment -->"
# The catalog of the project's own standard variables. Most projects have none.
CATALOG = "standards/environment.toml"


def standard_defaults(head):
    """Start from the shared catalog, then add the variables of the project. The project wins on the same name."""
    shared = os.environ.get("STANDARDS")
    result = defaults(tomllib.loads((Path(os.environ["GITHUB_WORKSPACE"]) / shared).read_text())) if shared else {}
    own = read(CATALOG, head)
    return result | (defaults(parse(own, CATALOG, head)) if own is not None else {})


def parse(text, path, sha):
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        raise ValueError(f"Invalid TOML in {path!r} at {sha}") from None


def defaults(data):
    result = {}
    for name, entry in data.items():
        if (
            not isinstance(entry, dict)
            or "default" not in entry
            or not isinstance(entry.get("description"), str)
            or not entry["description"].strip()
        ):
            raise ValueError("Each standard needs a default and a description")
        result[name] = entry["default"]
    return result


def variables(data):
    env = data.get("env", {})
    # Compare declarations, not the effective values in a particular environment.
    tables = env if isinstance(env, list) else [env]
    if not all(isinstance(table, dict) for table in tables):
        raise ValueError("Expected a mise environment table")
    return {
        k: v for table in tables for k, v in table.items() if k not in ("_", "mise")
    }


def revisions(files, base, head):
    """A rename can move a variable into or out of a project's scope."""
    paths = {}
    for file in files:
        if file["status"] != "added":
            paths.setdefault(
                file.get("previous_filename", file["filename"]), set()
            ).add(base)
        if file["status"] != "removed":
            paths.setdefault(file["filename"], set()).add(head)
    for path, refs in sorted(paths.items()):
        if path == CATALOG or Path(path).name == "mise.toml":
            yield path, refs


def declaration_lines(text, catalog):
    # tomllib returns values without positions. Only anchor simple declarations
    # where a line of a multiline string can't masquerade as a key or header.
    if '"""' in text or "'''" in text:
        return {}
    key = r"""(["']?)(?P<name>[\w-]+)\1"""
    lines = {}
    table = None
    for number, line in enumerate(text.split("\n"), 1):
        line = line.lstrip()
        if line.startswith("["):
            header = re.match(rf"\[\[?\s*{key}\s*\]\]?", line)
            table = header["name"] if header else None
            if catalog and table:
                lines[table] = number
        elif not catalog and table == "env":
            if assignment := re.match(rf"{key}\s*=", line):
                lines[assignment["name"]] = number
    return lines


def load(path, sha, repo):
    text = read(path, sha)
    if text is None:
        raise RuntimeError(f"Cannot read {path!r} at {sha}")
    data = parse(text, path, sha)
    values = defaults(data) if path == CATALOG else variables(data)
    lines = declaration_lines(text, path == CATALOG)
    file_url = f"{repo}/blob/{sha}/{quote(path)}"
    return {
        name: (value, file_url + (f"#L{lines[name]}" if name in lines else ""))
        for name, value in values.items()
    }


def display_default(value):
    if value is None:
        return "—"
    # Quote strings so an empty default is distinct from an absent variable.
    text = json.dumps(value, ensure_ascii=False, default=str)
    text = text.replace("`", r"\u0060").replace("|", r"\|")
    return f"`{text}`"


def display_project(value, numeric):
    if value is None:
        return "—"
    is_default = isinstance(value, dict) and value.keys() == {"default"}
    if is_default:
        value = value["default"]
    if numeric and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", str(value)):
        return ("Default " if is_default else "") + code_span(str(value))
    return "Default (hidden)" if is_default else "Hidden"


def table(path, old, new, standards):
    catalog = path == CATALOG
    rows = []
    for name in sorted(old.keys() | new.keys()):
        before, old_url = old.get(name, (None, None))
        after, new_url = new.get(name, (None, None))
        if type(before) is type(after) and before == after:
            continue
        change = (
            "Added" if name not in old else "Removed" if name not in new else "Changed"
        )
        cells = [f"[{code_span(name)}]({new_url or old_url})", change]
        if catalog:
            cells += [display_default(before), display_default(after)]
        else:
            default = standards.get(name)
            numeric = type(default) in (int, float)
            cells += [
                "Yes" if name in standards else "No",
                display_default(default),
                display_project(before, numeric),
                display_project(after, numeric),
            ]
        rows.append("| " + " | ".join(cells) + " |")
    if not rows:
        return []
    if catalog:
        return [
            "### Standard variables",
            "",
            "| Variable | Change | Default before | Default after |",
            "| --- | --- | --- | --- |",
            *rows,
        ]
    return [
        "### " + code_span(path),
        "",
        "| Variable | Change | Standard name | Default | Before | After |",
        "| --- | --- | --- | --- | --- | --- |",
        *rows,
    ]


def report(files, base, head, url):
    repo = url.rsplit("/pull/", 1)[0]
    standards = standard_defaults(head)
    lines = []
    for path, refs in revisions(files, base, head):
        old = load(path, base, repo) if base in refs else {}
        new = load(path, head, repo) if head in refs else {}
        section = table(path, old, new, standards)
        if section:
            lines.extend(["", *section])
    if not lines:
        return None
    return "\n".join([SIGNATURE, f"## Environment variables for {code_span(head[:7])}", *lines])


def render(number, base, head, url):
    return report(changed_files(number), base, head, url)


if __name__ == "__main__":
    update(SIGNATURE, render)
