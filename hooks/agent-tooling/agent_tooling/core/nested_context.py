"""Nested AGENTS.md rendering shared by agent targets."""


def render_nested_context(found, heading, limit, unit):
    """Render nested AGENTS.md bodies in order, stopping at the first over the limit."""
    parts = []
    total = 0
    for rel, content in found:
        block = f"{rel}:\n{content}\n"
        if total + len(block) > limit:
            parts.append(f"(truncated: remaining AGENTS.md files omitted, over {limit} {unit})")
            break
        parts.append(block)
        total += len(block)
    return heading + "\n\n" + "\n".join(parts)
