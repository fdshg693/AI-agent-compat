"""Blocks structured edits of generated files and names the source to edit instead.

Only the agents' file editing tools are covered. A shell command that writes to a
protected file is NOT stopped, which is also why regenerating keeps working.

What is protected comes from every `.agents/protect-generated.json` found in the folders
above the edited file:

    {"rules": [{"paths": ["generated/**", "!generated/README.md"],
                "source": "templates/", "command": "make generate"}]}

`paths` are relative to the folder that contains `.agents/`. `*` and `?` stay inside one
folder, a whole `**` segment spans any number of them, and other characters are literal.
A glob starting with `!` excludes files from its own rule, wherever it stands in the list.
"""

from __future__ import annotations

import json
import os
import re
import unicodedata
from dataclasses import dataclass

from agent_hook_kit import BeforeTool, Deny, Hook

CONFIG = os.path.join(".agents", "protect-generated.json")
DISABLE = "PROTECT_GENERATED_DISABLE"

hook = Hook("protect_generated", on_error="deny")


class ConfigError(Exception):
    """The config file exists but cannot be used."""


@dataclass(frozen=True)
class Rule:
    include: tuple[str, ...]
    exclude: tuple[str, ...]
    source: str | None
    command: str | None


@hook.before_tool(tools=("write",))
def protect(event: BeforeTool) -> Deny | None:
    if os.environ.get(DISABLE) == "1":
        return None
    reasons = [reason for path in event.paths if (reason := denial(path.path))]
    if not reasons:
        return None
    return Deny(
        "\n".join(reasons) + "\nThis hook does not block regenerating files with their command."
        " If a file really must be edited by hand (for example to resolve a merge conflict), ask"
        f" the user first: the hook is off when the agent is started with {DISABLE}=1."
    )


def denial(path: str) -> str | None:
    # Both spellings count: a link can lead into a protected folder or be inside one.
    places = list(dict.fromkeys([os.path.abspath(path), os.path.realpath(path)]))
    found = [(place, root) for place in places for root in parents(place)]
    # Checked before any config is read, so that a broken one can be repaired.
    if any(same_file(place, os.path.join(root, CONFIG)) for place, root in found):
        return None
    for place, root in found:
        config = os.path.join(root, CONFIG)
        try:
            rules = load(config)
        except ConfigError as error:
            return (
                f"{path} cannot be edited: {config} is broken ({error}), so what it protects is"
                " unknown. Repair that file first; editing it is allowed."
            )
        for rule in rules:
            if matches(rule, os.path.relpath(place, root), ignore_case(config)):
                return explain(path, config, rule)
    return None


def explain(path: str, config: str, rule: Rule) -> str:
    text = f"{path} is a generated file (rule in {config}). Do not edit it."
    if rule.source:
        text += f" Edit the source instead: {rule.source}."
    if rule.command:
        text += f" Then regenerate it with: {rule.command}"
    return text


def parents(path: str) -> list[str]:
    folders = [os.path.dirname(path)]
    while (parent := os.path.dirname(folders[-1])) != folders[-1]:
        folders.append(parent)
    return folders


def same_file(left: str, right: str) -> bool:
    try:
        return os.path.samefile(left, right)
    except OSError:  # one of them does not exist yet
        return os.path.realpath(left) == os.path.realpath(right)


def load(config: str) -> list[Rule]:
    """Returns no rules if there is no config file."""
    try:
        with open(config, encoding="utf-8-sig") as file:
            data = json.load(file)
    except (FileNotFoundError, NotADirectoryError):
        if os.path.islink(config):
            raise ConfigError("it is a link to a missing file") from None
        return []
    except OSError as error:
        raise ConfigError(f"cannot read it: {error.strerror}") from error
    except (ValueError, RecursionError) as error:
        raise ConfigError(f"not valid JSON: {error}") from error
    rules = data.get("rules") if isinstance(data, dict) else None
    if not isinstance(rules, list):
        raise ConfigError('it must be an object with a "rules" list')
    return [parse_rule(rule, f"rules[{index}]") for index, rule in enumerate(rules)]


def parse_rule(rule: object, where: str) -> Rule:
    if not isinstance(rule, dict):
        raise ConfigError(f"{where} must be an object")
    paths = rule.get("paths")
    if not isinstance(paths, list) or not all(isinstance(glob, str) for glob in paths):
        raise ConfigError(f"{where}.paths must be a list of strings")
    for glob in paths:
        # These could never match, so the files would silently stay unprotected.
        if "\\" in glob or {"", ".", ".."} & set(glob.removeprefix("!").split("/")):
            raise ConfigError(
                f"{where}.paths: {glob!r} must be a relative path with single '/' between names"
            )
    include = tuple(glob for glob in paths if not glob.startswith("!"))
    if not include:
        raise ConfigError(f"{where}.paths needs at least one glob without '!'")
    for key in ("source", "command"):
        if key in rule and not isinstance(rule[key], str):
            raise ConfigError(f"{where}.{key} must be a string")
    exclude = tuple(glob[1:] for glob in paths if glob.startswith("!"))
    return Rule(include, exclude, rule.get("source"), rule.get("command"))


def ignore_case(config: str) -> bool:
    """Whether the file system that holds this existing file ignores case."""
    folder, name = os.path.split(config)
    return os.path.exists(os.path.join(folder, name.upper()))


def matches(rule: Rule, relative: str, any_case: bool) -> bool:
    path = unicodedata.normalize("NFC", relative.replace(os.sep, "/"))
    flags = re.DOTALL | (re.IGNORECASE if any_case else 0)

    def hit(globs: tuple[str, ...]) -> bool:
        return any(re.fullmatch(to_regex(glob), path, flags) for glob in globs)

    return hit(rule.include) and not hit(rule.exclude)


def to_regex(glob: str) -> str:
    wildcards = {"*": "[^/]*", "?": "[^/]"}
    *folders, name = unicodedata.normalize("NFC", glob).split("/")

    def segment(text: str) -> str:
        return "".join(wildcards.get(char, re.escape(char)) for char in text)

    start = "".join("(?:[^/]+/)*" if part == "**" else segment(part) + "/" for part in folders)
    return start + (".+" if name == "**" else segment(name))
