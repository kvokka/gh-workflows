"""Find instructions that disappear from one file and appear in another."""

import re
from collections import defaultdict

from laws import headers
from markdown import prose
from markdown_code import code_span

LIST = re.compile(r"^(?:[-+*]|\d+[.)])\s+")
LINK = re.compile(r"\[([^\[\]]*)\](?:\((?:[^()]|\([^()]*\))*\)|\[[^\]]*\])")
END = re.compile(r"(?<=[.!?。！？])\s+")


def sentences(text):
    """Keep the first source line when a sentence wraps or shares a list item."""
    parts = []
    start = previous = -1
    for index, line in prose(text.splitlines()):
        line = line.strip()
        skip = not line or line.startswith(("#", "|"))
        if parts and (index != previous + 1 or LIST.match(line) or skip):
            yield start, " ".join(parts)
            parts.clear()
        previous = index
        if skip:
            continue
        for part in END.split(LIST.sub("", line)):
            if not parts:
                start = index + 1
            parts.append(part)
            if part.endswith((".", "!", "?", "。", "！", "？")):
                yield start, " ".join(parts)
                parts.clear()
    if parts:
        yield start, " ".join(parts)


def instructions(revision):
    result = {}
    if revision.agents or revision.law:
        for line, sentence in sentences(revision.text):
            plain = LINK.sub(r"\1", sentence)
            words = tuple(re.findall(r"[^\W_]+", plain.casefold()))
            if len(words) >= 2:
                result.setdefault(words, line)
    return result


def delivery(revision):
    if revision.agents:
        return "Repository instructions" if revision.path == "AGENTS.md" else "Directory instructions"
    parts = [revision.audience]
    for key in ("groups", "files"):
        values = revision.header.get(key)
        if isinstance(values, list) and values and all(isinstance(value, str) for value in values):
            labels = map(code_span, sorted(values))
            parts.append(key + " " + ", ".join(labels))
    if revision.header.get("sourceExtensions") is True:
        parts.append("`sourceExtensions`")
    return " · ".join(parts)


def added_readers(old, new, before, after):
    if before.presets is None or after.presets is None:
        return []
    source, target = before.laws.get(old.path), after.laws.get(new.path)
    if not source or not target or not source.size or not target.size:
        return []
    return sorted(set(after.presets.loading(target.groups)) - set(before.presets.loading(source.groups)))


def wider(old, new):
    """Flag obvious expansions. Group names alone don't establish preset membership."""
    if new.agents:
        return new.path == "AGENTS.md"
    if None not in (old.scope, new.scope) and headers.reach(new.scope) > headers.reach(old.scope):
        return True
    return bool(new.header.get("groups")) and not old.agents and not old.header.get("groups")


class Transfers:
    def __init__(self, link):
        self.link = link
        self.removed = defaultdict(list)
        self.added = defaultdict(list)

    def compare(self, old, new):
        before, after = instructions(old), instructions(new)
        # The file diff already reports a rename with unchanged delivery.
        retained = before.keys() & after.keys() if old.path == new.path or delivery(old) == delivery(new) else set()
        for words, line in before.items():
            if words not in retained:
                self.removed[words].append((old, line))
        for words, line in after.items():
            if words not in retained:
                self.added[words].append((new, line))

    def location(self, revision, line):
        return f"{self.link(revision.path, revision.path, revision.sha, line)} ({delivery(revision)})"

    def section(self, before, after):
        pairs = {}
        for words, sources in self.removed.items():
            destinations = self.added.get(words, [])
            # Repeated boilerplate has no unique source or destination.
            if len(sources) != 1 or len(destinations) != 1:
                continue
            old, start = sources[0]
            new, end = destinations[0]
            if old.path != new.path:
                pairs.setdefault((old, new), []).append((start, end))
        if not pairs:
            return
        yield ""
        yield "### Instruction moves"
        yield ""
        yield "Compare meaning, audience, and delivery. Links point to the first matching sentence in each pair."
        yield ""
        for (old, new), matches in pairs.items():
            start, end = matches[0]
            added = added_readers(old, new, before, after)
            warning = "**Possible wider audience** · " if added or wider(old, new) else ""
            if added:
                warning += "Added at startup: " + ", ".join(f"`{name}`" for name in added) + " · "
            count = f" · {len(matches)} sentences" if len(matches) > 1 else ""
            yield f"- {warning}{self.location(old, start)} → {self.location(new, end)}{count}"
