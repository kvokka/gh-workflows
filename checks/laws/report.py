"""Report the changes to laws, owner decisions and documentation between two revisions of one repository."""

import difflib
import re
import tomllib
from collections import Counter

from laws import headers, moves, sizes
from laws.labels import label
from markdown import MARKERS, front_matter_end, scopes, sections
from settings import CONFIG, load

# GitHub rejects a comment above 65,536 characters.
LIMIT = 60000
TITLES = {"decisions": "Owner decisions", "laws": "Laws"}
INVALID = "Invalid scope"


class Revision:
    """One side of a changed file: what it is and who reads it."""

    def __init__(self, path, sha, present, config, repository):
        self.path, self.sha = path, sha
        self.allowed = {key: set(scopes(path, config[key])) if present else set() for key in TITLES}
        self.agents = present and path.split("/")[-1] == "AGENTS.md"
        self.law = present and "" in self.allowed["laws"]
        self.assignment = present and path in config["presets"]
        # A file or section the settings name is reported whole.
        self.dedicated = present and any(
            not spec.endswith("/") and spec.partition("#")[0] == path for spec in config["decisions"]
        )
        self.page = (
            present
            and path.lower().endswith((".md", ".markdown"))
            and not self.law
            and not (self.dedicated and "" in self.allowed["decisions"])
        )
        self.text = ""
        if self.page or self.assignment or self.law or self.agents or any(self.allowed.values()):
            self.text = repository.read(path, sha)
            if self.text is None:
                raise RuntimeError(f"Cannot read {path!r} at {sha}")
        self.title, self.scope, self.header = "", None, {}
        if self.text and not self.assignment:
            self.describe()

    def describe(self):
        """Keep reporting changes even when the proposed YAML is invalid."""
        try:
            self.header = headers.read(self.path, self.text)
            if isinstance(self.header.get("title"), str):
                self.title = self.header["title"].strip()
            self.scope = headers.scope(self.header)
        except ValueError:
            self.header = {}

    @property
    def audience(self):
        return label(self.scope) if self.scope else INVALID


def audience(old, new):
    return " → ".join(dict.fromkeys(filter(None, (old, new))))


def page_entry(old, new, link):
    if not new.page:
        return old.audience, f"~~{link(old.path, old.path, old.sha)}~~"
    target = link(new.path, new.path, new.sha)
    if not old.page:
        return new.audience, target
    if old.path != new.path:
        target = f"{link(old.path, old.path, old.sha)} → {target}"
    return audience(old.audience, new.audience), target


def blocks(revision, key, include_metadata):
    """Match sections by their full heading path, even when line numbers move."""
    lines = revision.text.splitlines()
    if key == "assignments":
        # Treat configuration as plain text, including TOML comments.
        return {((), 1): (1, [revision.path, *lines])} if revision.assignment else {}
    header = front_matter_end(lines)
    result = {}
    counts = Counter()
    has_h1 = False
    for titles, start, block in sections(lines, revision.allowed[key]):
        if start == 1 and header:
            if include_metadata:
                result[None] = (1, block[:header])
            while header < len(block) and not block[header].strip():
                header += 1
            block = block[header:]
            start += header
        # Removing a document H1 must not rename all its subsections.
        if revision.title and len(titles) == 1:
            has_h1 = start == header + 1 and block[0].lstrip().startswith(("# ", "#\t"))
        if has_h1:
            titles = titles[1:]
        while block and not block[-1].strip():
            block.pop()
        if block:
            counts[titles] += 1
            result[titles, counts[titles]] = (start, block)
    return result


def diff(old, new):
    """Keep unchanged lines as context and preserve the original Markdown."""
    rows = []
    for op, a, b, c, d in difflib.SequenceMatcher(None, old, new).get_opcodes():
        if op == "equal":
            rows.extend("  " + line for line in old[a:b])
        else:
            rows.extend("- " + line for line in old[a:b])
            rows.extend("+ " + line for line in new[c:d])
    # A closing fence in a Markdown example must stay inside the diff.
    longest = max((len(run) for line in rows for run in re.findall(r"`+", line)), default=0)
    fence = "`" * max(3, longest + 1)
    return "\n".join([fence + "diff", *rows, fence])


def changes(old, new, key, link, prefix=""):
    # A title change affects the label, not the identity of each section.
    include_metadata = key == "laws" or bool(old.text and new.text)
    prior = blocks(old, key, include_metadata)
    current = blocks(new, key, include_metadata)
    # Elsewhere the crown picks the owner's statements. Law diffs already show theirs.
    crowned_only = key == "decisions" and not (old.dedicated or new.dedicated)
    in_laws = old.allowed.get("laws") or new.allowed.get("laws")
    for section in current | prior:
        before = prior.get(section, (None, []))[1]
        after = current.get(section, (None, []))[1]
        if before == after:
            continue
        if crowned_only and (in_laws or MARKERS["decisions"] not in "".join(before + after)):
            continue
        source, number = (new, current[section][0]) if after else (old, prior[section][0])
        if section is None:
            titles = (source.title or source.path, "Front matter")
        else:
            titles = (source.title, *section[0]) if source.title else section[0]
        heading = " → ".join(titles) or source.path
        yield f"#### {prefix}{link(heading, source.path, source.sha, number)}", diff(before, after)


def report(repository, base, head, links, name):
    """Return the Markdown, or None if the change concerns none of its subjects."""
    link = links.link
    texts = [repository.read(CONFIG, revision) or "" for revision in (base, head)]
    before, after = map(load, texts)
    # A change cannot hide edits by removing a path from its own permissions.
    config = {key: list(dict.fromkeys([*after[key], *before[key]])) for key in (*TITLES, "presets")}
    more = f"{links.url}/compare/{base}...{head}" if links.url and head != links.local else None

    def see(text):
        return f"[{text}]({more})" if more else text

    files = repository.changes(base, head)
    groups = {key: [] for key in (*TITLES, "assignments")}
    lines = [f"## Laws, decisions and documentation for {name}"]
    if any(before[key] != after[key] for key in TITLES):
        lines.append(f"Marker permissions changed. Review {see(CONFIG)}.")
    if before["presets"] != after["presets"]:
        lines.append(f"The list of preset files changed. Review {see(CONFIG)}.")
    if len({repr(tomllib.loads(text).get("platform")) for text in texts}) > 1:
        lines.append(f"Platform changed. Review {see(CONFIG)}.")
    pages = {}
    transfers = moves.Transfers(link)
    for file in files:
        old = Revision(file.old, base, not file.added, config, repository)
        new = Revision(file.new, head, not file.removed, config, repository)
        transfers.compare(old, new)
        if old.page or new.page:
            area, entry = page_entry(old, new, link)
            pages.setdefault(area, []).append(entry)
        if old.assignment or new.assignment:
            groups["assignments"].extend(changes(old, new, "assignments", link))
        for key in TITLES:
            permitted, allowed = old.allowed[key], new.allowed[key]
            if not permitted and not allowed:
                continue
            prefix = ""
            if key == "laws":
                prefix = audience(permitted and old.audience, allowed and new.audience) + " · "
                if old.path != new.path and permitted and allowed:
                    groups[key].append((f"#### {prefix}{see('Law moved')}", diff([old.path], [new.path])))
            groups[key].extend(changes(old, new, key, link, prefix))

    # Put the bounded size tables first so long diffs can't displace them.
    old_sizes, new_sizes = sizes.compare(repository, files, base, head, config)
    moved = {file.new: file.old for file in files if file.moved}
    lines.extend(sizes.section(old_sizes, new_sizes, moved, link, LIMIT // 2))
    # Reserve space for the document list and diffs even after a large reorganization.
    lines.extend(sizes.clip(transfers.section(old_sizes, new_sizes), LIMIT // 4))

    # Keep whole sections and a note when the report reaches its limit.
    rest = f"\n\n{see('See the remaining changes')}"
    body = "\n".join(lines)
    # A long law or assignment diff must not displace the list of documents.
    if pages:
        body += "\n\n### Documentation"
        for area, entries in pages.items():
            for index, entry in enumerate(entries):
                group = f"\n\n#### {area}\n" if index == 0 else ""
                part = f"{group}\n- {entry}"
                if len(body) + len(part) + len(rest) > LIMIT:
                    return body + rest
                body += part
    titles = {**TITLES, "assignments": "Reading and check assignments"}
    for key, items in groups.items():
        for index, (section, patch) in enumerate(items):
            group = f"\n\n### {titles[key]}" if index == 0 else ""
            for part in (f"{group}\n\n{section}", f"\n\n{patch}"):
                if len(body) + len(part) + len(rest) > LIMIT:
                    return body + rest
                body += part
    return body if len(lines) > 1 or pages or any(groups.values()) else None
