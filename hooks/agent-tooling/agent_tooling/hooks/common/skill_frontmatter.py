"""Reading the frontmatter of SKILL.md files, and finding a skill by its name.

Needs PyYAML, so a hook that uses this has to declare it. A missing or malformed SKILL.md
counts as "no frontmatter": one bad file must not hide the other skills.
"""

import yaml

from agent_tooling.core.fs_links import find_files


def read_frontmatter(skill_md_path):
    try:
        text = skill_md_path.read_text(encoding="utf-8")
    except OSError:
        return None
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    if end == -1:
        return None
    try:
        data = yaml.safe_load(text[3:end])
    except yaml.YAMLError:
        return None
    if not isinstance(data, dict):
        return None
    return data


def find_skill_dir_by_name(name, roots):
    """Search `roots` (iterable of Path) recursively for a SKILL.md whose
    frontmatter `name` matches `name` (case-insensitive).

    Falls back to a directory whose basename matches, if no frontmatter-name
    match is found anywhere across the roots. Scans all roots fully before
    falling back, so a real name match anywhere always wins over a
    directory-name coincidence.
    """
    name_lower = name.strip().lower()
    fallback = None
    for root in roots:
        if not root.is_dir():
            continue
        for skill_md in sorted(find_files(root, "SKILL.md")):
            frontmatter = read_frontmatter(skill_md)
            if frontmatter is None:
                continue
            fm_name = frontmatter.get("name")
            if isinstance(fm_name, str) and fm_name.strip().lower() == name_lower:
                return skill_md.parent
            if fallback is None and skill_md.parent.name.lower() == name_lower:
                fallback = skill_md.parent
    return fallback
