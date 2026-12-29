"""Resolve which groups of laws each preset of this repository loads. Never look for a preset outside it."""

import re
import tomllib
from dataclasses import dataclass, field

NAME = re.compile("[a-z][a-z0-9-]*")
# Deeply nested TOML exhausts the parser's recursion limit.
INVALID = (AttributeError, RecursionError, TypeError, ValueError)


def names(values, label):
    if not isinstance(values, list) or any(not isinstance(item, str) or not NAME.fullmatch(item) for item in values):
        raise ValueError(f"Expected a list of group names for {label}")
    return set(values)


@dataclass
class Presets:
    groups: dict = field(default_factory=dict)
    # Presets that build on one from elsewhere, with the name of that one.
    outside: dict = field(default_factory=dict)

    def loading(self, groups):
        return [name for name, loaded in self.groups.items() if loaded & set(groups)]


def resolve(texts):
    """Combine the preset files in order. A later file can extend a preset of an earlier one."""
    parents, own = {}, {}
    for text in texts:
        for name, spec in tomllib.loads(text).items():
            if not NAME.fullmatch(name) or not isinstance(spec, dict):
                raise ValueError(f"Invalid preset {name!r}")
            parent = spec.get("parent")
            if name in own and parent is not None:
                raise ValueError(f"Cannot give {name} a second parent")
            if parent is not None and (not isinstance(parent, str) or not NAME.fullmatch(parent)):
                raise ValueError(f"Expected one parent for {name}")
            parents.setdefault(name, parent)
            own.setdefault(name, set()).update(
                names(spec.get("required", []), "required"), names(spec.get("mainAgent", []), "mainAgent"))
    result = Presets()
    for name in own:
        chain = [name]
        while (parent := parents[chain[-1]]) in own:
            if parent in chain:
                raise ValueError(f"Preset cycle at {parent}")
            chain.append(parent)
        result.groups[name] = set().union(*(own[item] for item in chain))
        if parent is not None:
            result.outside[name] = parent
    return result
