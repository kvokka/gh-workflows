"""Read the project's settings for the checks and the report."""

import re
import tomllib
from pathlib import Path

import processes

CONFIG = ".engineering-principles.toml"
DEFAULTS = tomllib.loads(Path(__file__).with_name("defaults.toml").read_text())


def validate_paths(key, paths):
    if not isinstance(paths, list):
        raise TypeError(f"{CONFIG}: {key} must be a list of paths")
    for path in paths:
        if not isinstance(path, str) or not path:
            raise ValueError(f"{CONFIG}: invalid path in {key}")
        name, sep, section = path.partition("#")
        if (
            not name
            or name.startswith(("/", "~"))
            or ".." in name.split("/")
            or (sep and (not section.strip() or name.endswith("/")))
        ):
            raise ValueError(f"{CONFIG}: invalid repository path {path!r}")


def source_files(source):
    defaults = DEFAULTS["sourceFiles"]
    if not isinstance(source, dict):
        raise TypeError(f"{CONFIG}: sourceFiles must be a table")
    if unknown := source.keys() - defaults.keys():
        raise ValueError(f"{CONFIG}: unknown settings {sorted(unknown)} in sourceFiles")
    merged = defaults | source
    if type(merged["maxLines"]) is not int or merged["maxLines"] < 1:
        raise ValueError(f"{CONFIG}: sourceFiles.maxLines must be a positive integer")
    extensions = merged["extensions"]
    if not isinstance(extensions, list) or not extensions or not all(
        isinstance(ext, str) and re.fullmatch("[a-z0-9]+", ext) for ext in extensions
    ):
        raise ValueError(f"{CONFIG}: expected sourceFiles.extensions without leading dots")
    patterns = source.get("ignore", [])
    if not isinstance(patterns, list) or not all(
        isinstance(p, str) and p and not re.search(r"[\r\n\0]", p) for p in patterns
    ):
        raise ValueError(f"{CONFIG}: expected one Git pattern per sourceFiles.ignore entry")
    return merged | {"ignore": defaults["ignore"] + patterns}


def load(text):
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ValueError(f"Invalid {CONFIG}: {error}") from error
    # Other tools keep their settings in the same file, so an unknown key at the top is no mistake here.
    config = DEFAULTS | {key: value for key, value in data.items() if key in DEFAULTS}
    if not isinstance(config["changelog"], bool):
        raise ValueError(f"{CONFIG}: changelog must be true or false")
    for key in ("laws", "decisions", "presets"):
        validate_paths(key, config[key])
    if any("#" in path or path.endswith("/") for path in config["presets"]):
        raise ValueError(f"{CONFIG}: presets must name files")
    config["sourceFiles"] = source_files(data.get("sourceFiles", {}))
    return config


def staged(path):
    return processes.output(["git", "show", ":" + path]).decode("utf-8", "replace")


def from_index():
    entry = processes.output(["git", "ls-files", "--stage", "--", CONFIG])
    if not entry:
        return load("")
    if not entry.startswith(b"100"):
        raise ValueError(f"Expected a regular project configuration: {CONFIG}")
    return load(staged(CONFIG))
