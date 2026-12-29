"""Turn the result of a scan into Markdown. The result can come from another job, so its text is untrusted."""

import json
import re

from markdown_code import code_span

# Characters of this part of the comment. The report on laws takes up to 60,000 of the 65,536 that GitHub accepts.
LIMIT = 5000
NAMES = 20
ITEMS = 100
FIELD = 200
# Linux accepts 128 KiB for one variable of the environment.
ENCODED = 100_000
SUMMARY = 120
NAME = 60
CAUSES = 10
TEXT = ("kind", "name", "version", "where", "id", "summary", "severity", "fixed")
DATABASE = "https://osv.dev"
LEVELS = ("critical", "high", "medium", "low", "")
KINDS = {"tools": "tool", "actions": "action"}
LISTS = ("uncovered", "failures", "lockfiles", "unscanned")


def dump(result, items=ITEMS):
    """Encode the result for another job, short enough for a variable of the environment."""
    def text(value):
        return value[:FIELD]

    ranked = sorted(result["findings"], key=rank)
    encoded = json.dumps(result | {
        "findings": [{key: text(value) if isinstance(value, str) else value for key, value in item.items()} for item in ranked[:items]],
        **{key: list(map(text, result[key][:items])) for key in LISTS}, "omitted": max(0, len(ranked) - items),
    })
    return encoded if len(encoded) <= ENCODED else dump(result, items // 2)


def load(text):
    """Return the result if it has the expected shape. Raise ValueError otherwise."""
    result = json.loads(text)
    try:
        valid = (
            re.fullmatch("|[0-9a-f]{40}", result["commit"])
            and all(isinstance(result["counts"][kind], int) for kind in KINDS)
            and isinstance(result.get("omitted", 0), int)
            and all(isinstance(result[key], list) for key in ("findings", *LISTS))
            and all(isinstance(name, str) for key in LISTS for name in result[key])
            and all(isinstance(item[key], str) for item in result["findings"] for key in TEXT)
            and all(item["update"] in (True, False, None) and item["severity"] in LEVELS for item in result["findings"])
        )
    except (AttributeError, KeyError, TypeError):
        valid = False
    if not valid:
        raise ValueError("Unexpected result of the scan")
    return result


def rank(item):
    return (not item["update"], LEVELS.index(item["severity"]), item["name"], item["id"])


def listed(names):
    shown = ", ".join(code_span(shorten(name, NAME)) for name in names[:NAMES])
    return shown + (f" and {len(names) - NAMES} more" if len(names) > NAMES else "")


def shorten(text, limit):
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def entry(item):
    known = re.fullmatch(r"[A-Z][A-Z0-9a-z-]+", item["id"])
    link = f"[{code_span(item['id'])}]({DATABASE}/vulnerability/{item['id']})" if known else code_span(item["id"])
    where = f" in {code_span(item['where'])}" if item["where"] else ""
    details = " · ".join(filter(None, (link, item["severity"], item["summary"] and code_span(shorten(item["summary"], SUMMARY)))))
    if item["update"]:
        advice = f"Update to {code_span(item['fixed'])}." if item["fixed"] else "The latest release fixes it."
    elif item["update"] is None:
        advice = "The latest release is unknown."
    else:
        advice = "The latest release has it too." if item["kind"] == "tool" else "The advisory names no fixed release."
    version = f" {code_span(item['version'])}" if item["version"] else ""
    return f"- {code_span(item['name'])}{version}{where}: {details}. {advice}"


def scanned(result):
    counts = result["counts"]
    parts = [f"{counts[kind]} {name}{'' if counts[kind] == 1 else 's'}" for kind, name in KINDS.items()]
    if result["lockfiles"]:
        return f"{parts[0]}, {parts[1]} and the packages of {listed(result['lockfiles'])}"
    return " and ".join(parts)


def rest(result):
    """Say what the scan left out."""
    text = f" No source covers {listed(result['uncovered'])}." if result["uncovered"] else ""
    if result["unscanned"]:
        text += f" Nobody scanned the packages of {listed(result['unscanned'])} here."
    return text


def quiet(result):
    return not (result["findings"] or result["failures"])


def render(result, head=""):
    """Return one line for a clean result and a section for any other."""
    if quiet(result):
        return f"No known vulnerabilities in {scanned(result)}.{rest(result)}"
    lines = ["## Known vulnerabilities", ""]
    if result["commit"] and head and result["commit"] != head:
        lines += [f"The scan read commit {code_span(result['commit'][:7])}, an earlier one.", ""]
    if result["failures"]:
        lines += ["**The scan is incomplete, so more can be affected:**", "", *(f"- {code_span(shorten(cause, SUMMARY))}" for cause in result["failures"][:CAUSES]), ""]
    helped = [entry(item) for item in sorted(result["findings"], key=rank) if item["update"]]
    others = [entry(item) for item in sorted(result["findings"], key=rank) if not item["update"]]
    tail = ["", f"Scanned {scanned(result)}.{rest(result)} This part only informs. It never blocks the pull request."]
    size = sum(len(line) + 1 for line in [*lines, *tail]) + 200
    omitted = result.get("omitted", 0)
    for items, before, after in (
        (helped, ["An update helps:", ""], [""]),
        # Nobody can act on these today, so they stay folded.
        (others, ["<details>", f"<summary>{len(others)} without a release that helps</summary>", ""], ["", "</details>", ""]),
    ):
        kept = []
        for item in items:
            size += len(item) + 1
            if size > LIMIT:
                omitted += 1
            else:
                kept.append(item)
        if kept:
            lines += [*before, *kept, *after]
    if omitted:
        lines += [f"{omitted} more findings don't fit here. Run `report-vulnerabilities` to see them.", ""]
    return "\n".join([*lines[:-1], *tail])
