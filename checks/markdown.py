"""Resolve marker permissions and Markdown sections."""

import re
from pathlib import PurePosixPath

MARKERS = {"decisions": "\U0001f451", "laws": "\u2696"}


def is_guidance_file(path):
    return path.suffix == ".md" and path.name not in {"README.md", "AGENTS.md"}


def scopes(path, paths):
    for spec in paths:
        name, _, section = spec.partition("#")
        if path == name or (
            name.endswith("/") and path.startswith(name) and is_guidance_file(PurePosixPath(path))
        ):
            yield section


def front_matter_end(lines):
    if lines[:1] == ["---"] and "---" in lines[1:]:
        return lines.index("---", 1) + 1
    return 0


def prose(lines):
    """Yield line indexes and text outside YAML and fenced examples."""
    fence = None
    first = front_matter_end(lines)
    for index, line in enumerate(lines):
        if index < first:
            continue
        if fence:
            if fence.fullmatch(line):
                fence = None
            continue
        opening = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)", line)
        if opening and (opening[1][0] == "~" or "`" not in opening[2]):
            marker = opening[1]
            fence = re.compile(rf" {{0,3}}{marker[0]}{{{len(marker)},}}[ \t]*")
            continue
        yield index, line


def headings(lines):
    """Yield Markdown heading paths, ignoring YAML and fenced examples."""
    stack = []
    for index, line in prose(lines):
        heading = re.match(r"^ {0,3}(#{1,6})[ \t]+(.+)", line)
        if heading:
            level = len(heading[1])
            while stack and stack[-1][0] >= level:
                stack.pop()
            title = re.sub(r"[ \t]+#+$", "", heading[2].strip())
            stack.append((level, title.lstrip("\U0001f451\u2696\ufe0f").strip()))
            yield index, tuple(name for _, name in stack)


def sections(lines, allowed):
    """Select each heading's own lines, including descendants of allowed headings."""
    if not allowed:
        return
    start, titles = 0, ()
    for end, following in headings(lines):
        if end > start and ("" in allowed or allowed.intersection(titles)):
            yield titles, start + 1, lines[start:end]
        start, titles = end, following
    if start < len(lines) and ("" in allowed or allowed.intersection(titles)):
        yield titles, start + 1, lines[start:]
