"""Compare how much law text of this repository each of its presets loads before and after a change."""

from dataclasses import dataclass, field
from pathlib import PurePosixPath

from laws import headers, presets
from laws.labels import label
from markdown import front_matter_end, is_guidance_file, scopes


@dataclass(frozen=True)
class Law:
    scope: str
    groups: tuple = ()
    conditional: bool = False  # A law needs groups or a condition. Without both, no session can load it.
    size: int = 0

    def key(self):
        return self.scope, self.groups, self.conditional and not self.groups


@dataclass
class Snapshot:
    revision: str
    laws: dict = field(default_factory=dict)
    presets: presets.Presets | None = field(default_factory=presets.Presets)  # None when the settings are invalid.

    def total(self, name, scope):
        if self.presets is None or name not in self.presets.groups:
            return None
        loaded = self.presets.groups[name]
        return sum(law.size for law in self.laws.values() if law.scope == scope and loaded.intersection(law.groups))

    def readers(self, scope, groups):
        """Name the presets that load this combination of groups."""
        if self.presets is None or not any((law.scope, law.groups) == (scope, groups) for law in self.laws.values()):
            return ""
        found = [f"`{name}`" for name in self.presets.loading(groups)]
        return f"Loaded: {', '.join(found)}" if found else "No preset of this repository"

    def unused(self):
        """Return the groups that a preset names and no law here has."""
        present = {group for law in self.laws.values() for group in law.groups}
        return set().union(*self.presets.groups.values()) - present if self.presets else set()


def body(text, path):
    lines = text.splitlines(keepends=True)
    start = front_matter_end(text.splitlines())
    value = "".join(lines[start:]).strip("\n")
    if not start or not value.strip():
        raise ValueError(f"Expected a nonempty law body in {path}")
    return value


def condition(values):
    """Return whether the header lists files that call for the law."""
    if not isinstance(values, list) or not all(isinstance(value, str) and relative(value) for value in values):
        raise ValueError("Expected a list of relative paths in files")
    return bool(values)


def relative(value):
    path = PurePosixPath(value)
    return bool(path.parts) and "\0" not in value and not path.is_absolute() and not {".git", ".."}.intersection(path.parts)


def measure(path, text):
    scope = headers.SELF
    try:
        header = headers.read(path, text)
        scope = headers.scope(header)
        if header.get("type") != "Laws":
            raise ValueError(f"Expected type: Laws in {path}")
        if any(not isinstance(header.get(key), str) or not header[key].strip() for key in ("title", "description")):
            raise ValueError(f"Expected a title and a description in {path}")
        source = header.get("sourceExtensions", False)
        if not isinstance(source, bool):
            raise ValueError(f"Expected true or false for sourceExtensions in {path}")
        groups = presets.names(header.get("groups", []), path)
        conditional = condition(header.get("files", [])) or source
        if not groups and not conditional:
            raise ValueError(f"Expected groups or files in {path}")
        return Law(scope, tuple(sorted(groups)), conditional, len(body(text, path)))
    except presets.INVALID:
        return Law(scope)


def laws_in(repository, revision, folders):
    """Return the paths of the laws that the settings name whole."""
    paths = {path for folder in folders if folder.endswith("/") for path in repository.listing(revision, folder)
             if is_guidance_file(PurePosixPath(path))}
    return paths | {path for path in folders if repository.files(revision).get(path, "").startswith("100")}


def compare(repository, changes, base, head, config):
    """Return the laws and presets of both revisions, found with the same settings."""
    def snapshot(revision):
        laws = {path: measure(path, repository.read(path, revision))
                for path in sorted(laws_in(repository, revision, config["laws"]))}
        try:
            found = presets.resolve(repository.read(path, revision) or "" for path in config["presets"])
        except presets.INVALID:
            found = None
        return Snapshot(revision, laws, found)

    def concerns(path):
        return path in config["presets"] or "" in scopes(path, config["laws"])

    if not any(concerns(change.old) or concerns(change.new) for change in changes):
        return Snapshot(base), Snapshot(head)
    return snapshot(base), snapshot(head)


def row(*cells):
    return "| " + " | ".join(cell.replace("|", "¦") for cell in cells) + " |"


def numbers(before, after, comparable=True):
    delta = (after or 0) - (before or 0)
    change = f"{delta:+,}" if delta else "0"
    return *("—" if n is None else f"{n:,}" for n in (before, after)), change if comparable else "—"


def preset_table(before, after, scope):
    comparable = before.presets is not None and after.presets is not None
    names = dict.fromkeys(name for side in (before, after) if side.presets for name in side.presets.groups)
    if not names:
        return []
    return ["", f"**{label(scope)}**", "", row("Preset", "Before", "After", "Change"), "| --- | ---: | ---: | ---: |", *(
        row(f"`{name}`", *numbers(*(side.total(name, scope) for side in (before, after)), comparable)) for name in names
    )]


def pairs(before, after, moved):
    """Match each law with its previous path, including files that swap names."""
    used = set()
    for new in after:
        old = moved.get(new, None if new in moved.values() else new)
        if old in before:
            used.add(old)
            yield old, new
        else:
            yield None, new
    yield from ((old, None) for old in before if old not in used)


def group_name(law, scope):
    audience = f"{label(law.scope)} · " if law.scope != scope else ""
    return audience + (", ".join(f"`{group}`" for group in law.groups)
                       or ("For specific changes" if law.conditional else "Invalid files"))


def breakdown(before, after, moved, link):
    """List a law that changes groups under both, so each group's total adds up."""
    groups = {}
    for old, new in pairs(before.laws, after.laws, moved):
        a, b = before.laws.get(old), after.laws.get(new)
        source = f"moved from {link(old, old, before.revision)}" if a and b and old != new else ""
        if a and b and a.key() == b.key():
            entries = [(b, new, after.revision, a.size, b.size, source)]
        else:
            entries = []
            if a:
                note = f"now in {group_name(b, a.scope)}" if b else "removed"
                entries.append((a, old, before.revision, a.size, None, note))
            if b:
                note = f"was in {group_name(a, b.scope)}" if a else "new"
                entries.append((b, new, after.revision, None, b.size, ", ".join(filter(None, (note, source)))))
        for law, path, revision, *change, note in entries:
            if law.groups and law.conditional:
                note = ", ".join(filter(None, (note, "other presets list it for specific changes")))
            groups.setdefault(law.key(), []).append((path, revision, change, note))
    previous = None
    for (scope, names, conditional), entries in sorted(groups.items(), key=lambda item: (-headers.reach(item[0][0]), item[0])):
        if scope != previous:
            yield from ("", f"**{label(scope)}**", "", row("Law", "Before", "After", "Change", "Notes"),
                        "| --- | ---: | ---: | ---: | --- |")
            previous = scope
        totals = [sum(n for n in side if n is not None) if any(n is not None for n in side) else None
                  for side in zip(*(change for _, _, change, _ in entries), strict=True)]
        note = "" if conditional else "Not counted" if not names else " → ".join(
            dict.fromkeys(filter(None, (side.readers(scope, names) for side in (before, after))))
        )
        yield row(f"**{group_name(Law(scope, names, conditional), scope)}**", *(f"**{n}**" for n in numbers(*totals)), note)
        for path, revision, change, note in sorted(entries, key=lambda entry: entry[0]):
            yield row(link(path, path, revision), *numbers(*change), note)


def clip(lines, limit):
    """Keep whole table rows. A change can add any number of laws and presets."""
    kept = []
    for line in lines:
        limit -= len(line) + 1
        if limit < 0:
            return [*kept, "", "The remaining rows don't fit in this report."]
        kept.append(line)
    return kept


def notes(before, after):
    """Say what the sizes leave out."""
    yield "The sizes count only the laws and presets of this repository."
    outside = {}
    for side in (before, after):
        outside.update(side.presets.outside if side.presets else {})
    if outside:
        listed = ", ".join(f"`{name}` on `{parent}`" for name, parent in sorted(outside.items()))
        yield f"Some presets build on one from elsewhere, so they load more than this: {listed}."
    if unused := sorted(before.unused() | after.unused()):
        yield f"No law of this repository has the groups {', '.join(f'`{name}`' for name in unused)}, which its presets name."
    for side, when in ((before, "before"), (after, "after")):
        if side.presets is None:
            yield f"The preset settings {when} this change are invalid. Their sizes are missing."
    if any(not law.groups and not law.conditional for side in (before, after) for law in side.laws.values()):
        yield "The sizes leave out law files with an invalid header or no text. The details list them."


def section(before, after, moved, link, limit):
    laws = [*before.laws.values(), *after.laws.values()]
    if not laws:
        return []
    audiences = sorted({law.scope for law in laws}, key=lambda scope: (-headers.reach(scope), scope))
    presets_here = any(side.presets is None or side.presets.groups for side in (before, after))
    summary = ["", "### Law sizes", "", (
        "Characters of law text each preset loads at the start of a session." if presets_here
        else "This repository has no presets, so the details list the characters of law text by group.")]
    for scope in audiences:
        summary += preset_table(before, after, scope)
    for note in notes(before, after):
        summary += ["", note]
    details = ["**Groups and laws**", *breakdown(before, after, moved, link)]
    return [
        *clip(summary, limit // 2), "", "<details>", "<summary>Sizes by group and law</summary>", "",
        *clip(details, limit // 2), "", "</details>",
    ]
